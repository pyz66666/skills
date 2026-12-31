#!/usr/bin/env python3
"""Unified, platform-agnostic media fetcher with token-aware fallback strategy.

Pipeline (low token cost -> high token cost):
  1. Metadata only
  2. Subtitles (cleaned, deduplicated, compact timestamps)
  3. Audio (local Whisper ASR if installed, otherwise compressed mono audio)
  4. Optional scene-change keyframes + tiled contact sheet (via ffmpeg)
  5. Full 360p MP4 only when <= max_direct_video_sec or --allow-full-video

Outputs a single JSON document to stdout for reliable agent parsing.
"""

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from adapters import bilibili as bili_adapter  # noqa: E402

SEARCH_PATHS = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]

AUDIO_EXTS = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".aac", ".opus"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".flv", ".avi", ".m4v"}
SUB_EXTS = {".srt", ".vtt", ".ass", ".txt", ".lrc"}


def find_bin(name: str) -> Optional[str]:
    found = shutil.which(name)
    if found:
        return found
    for d in SEARCH_PATHS:
        candidate = os.path.join(d, name)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def detect_tools() -> Dict[str, Optional[str]]:
    return {
        "ffmpeg": find_bin("ffmpeg"),
        "ffprobe": find_bin("ffprobe"),
        "yt_dlp": find_bin("yt-dlp"),
        "mlx_whisper": find_bin("mlx_whisper"),
        "faster_whisper": find_bin("faster-whisper"),
        "whisper": find_bin("whisper"),
    }


def probe_duration(path: str, ffprobe: Optional[str]) -> Optional[float]:
    if not ffprobe or not os.path.isfile(path):
        return None
    try:
        proc = subprocess.run(
            [
                ffprobe, "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                path,
            ],
            capture_output=True, text=True, timeout=15,
        )
        val = proc.stdout.strip()
        return round(float(val), 1) if val else None
    except Exception:
        return None


def clean_subtitle_file(raw_path: str, out_path: str) -> str:
    """Clean .srt/.vtt/.ass/.txt subtitles into compact deduplicated text."""
    with open(raw_path, "r", encoding="utf-8", errors="ignore") as f:
        text = f.read()

    lines_out: List[str] = []
    prev = ""
    current_ts = ""

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        # Skip VTT/SRT metadata & sequence numbers
        if line in ("WEBVTT",) or line.startswith(("Kind:", "Language:", "NOTE ")):
            continue
        if re.fullmatch(r"\d+", line):
            continue
        # Extract timestamp from SRT/VTT cue lines
        m_cue = re.match(r"(\d{1,2}:)?(\d{2}:\d{2})[.,]\d+\s*-->", line)
        if m_cue:
            current_ts = (m_cue.group(1) or "") + m_cue.group(2)
            continue
        # Already compact [MM:SS] format
        m_compact = re.match(r"\[(\d{2}:\d{2}(?::\d{2})?)\]\s*(.+)", line)
        if m_compact:
            current_ts, line = m_compact.group(1), m_compact.group(2).strip()
        # Strip inline HTML/VTT tags
        line = re.sub(r"<[^>]+>", "", line).strip()
        if not line or line == prev:
            continue
        prev = line
        prefix = f"[{current_ts}] " if current_ts else ""
        lines_out.append(f"{prefix}{line}")
        current_ts = ""

    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines_out) + ("\n" if lines_out else ""))
    return out_path


def extract_audio(
    src_video: str,
    dest_audio: str,
    ffmpeg: str,
    time_range: Optional[str] = None,
) -> Optional[str]:
    cmd = [ffmpeg, "-y", "-v", "error"]
    if time_range and "-" in time_range:
        start, end = time_range.split("-", 1)
        cmd += ["-ss", start.strip(), "-to", end.strip()]
    cmd += ["-i", src_video, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k", dest_audio]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0 or not os.path.isfile(dest_audio):
        return None
    return dest_audio


def run_local_asr(audio_path: str, out_dir: str, tools: Dict[str, Optional[str]]) -> Optional[str]:
    """Run local Whisper ASR if installed; returns transcript txt path or None."""
    if tools.get("whisper"):
        proc = subprocess.run(
            [tools["whisper"], audio_path, "--output_format", "txt", "--output_dir", out_dir],
            capture_output=True, text=True, timeout=600,
        )
        base = os.path.splitext(os.path.basename(audio_path))[0]
        candidate = os.path.join(out_dir, f"{base}.txt")
        if proc.returncode == 0 and os.path.isfile(candidate):
            return candidate
    if tools.get("mlx_whisper"):
        proc = subprocess.run(
            [tools["mlx_whisper"], audio_path, "--output-format", "txt", "--output-dir", out_dir],
            capture_output=True, text=True, timeout=600,
        )
        base = os.path.splitext(os.path.basename(audio_path))[0]
        candidate = os.path.join(out_dir, f"{base}.txt")
        if proc.returncode == 0 and os.path.isfile(candidate):
            return candidate
    return None


def extract_scene_frames(
    video_path: str,
    out_dir: str,
    prefix: str,
    ffmpeg: str,
    max_frames: int = 12,
    scene_threshold: float = 0.3,
) -> Dict[str, object]:
    """Extract scene-change keyframes and tile them into compact contact sheets."""
    frames_dir = os.path.join(out_dir, f"{prefix}_frames")
    os.makedirs(frames_dir, exist_ok=True)
    # Remove stale frames
    for old in glob.glob(os.path.join(frames_dir, "frame_*.jpg")):
        os.remove(old)

    pattern = os.path.join(frames_dir, "frame_%03d.jpg")
    cmd = [
        ffmpeg, "-y", "-v", "error", "-i", video_path,
        "-vf", f"select='gt(scene,{scene_threshold})',scale=640:-2",
        "-vsync", "vfr", "-frames:v", str(max_frames), "-q:v", "4",
        pattern,
    ]
    subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    frames = sorted(glob.glob(os.path.join(frames_dir, "frame_*.jpg")))

    # Fallback: evenly spaced frames if scene detection found too few
    if len(frames) < 2:
        cmd_fb = [
            ffmpeg, "-y", "-v", "error", "-i", video_path,
            "-vf", f"fps=1/30,scale=640:-2",
            "-frames:v", str(max_frames), "-q:v", "4",
            pattern,
        ]
        subprocess.run(cmd_fb, capture_output=True, text=True, timeout=120)
        frames = sorted(glob.glob(os.path.join(frames_dir, "frame_*.jpg")))

    sheets: List[str] = []
    # Pack up to 6 frames per 2x3 contact sheet
    if frames:
        sheet_pattern = os.path.join(out_dir, f"{prefix}_sheet_%02d.jpg")
        tile_cmd = [
            ffmpeg, "-y", "-v", "error",
            "-pattern_type", "glob", "-i", os.path.join(frames_dir, "frame_*.jpg"),
            "-vf", "tile=2x3:padding=4:color=black",
            "-q:v", "3",
            sheet_pattern,
        ]
        proc = subprocess.run(tile_cmd, capture_output=True, text=True, timeout=60)
        if proc.returncode == 0:
            sheets = sorted(glob.glob(os.path.join(out_dir, f"{prefix}_sheet_*.jpg")))

    return {"frame_paths": frames, "contact_sheets": sheets}


def is_direct_media_url(target: str) -> bool:
    if not target.startswith(("http://", "https://")):
        return False
    path = urllib.parse.urlparse(target).path.lower()
    ext = os.path.splitext(path)[1]
    return ext in (AUDIO_EXTS | VIDEO_EXTS | SUB_EXTS)


def fetch_ytdlp(
    target: str,
    out_dir: str,
    ytdlp_bin: str,
    mode: str,
    max_height: int,
    cookie: str,
    cookies_from_browser: str,
) -> Tuple[dict, List[str]]:
    warnings: List[str] = []
    auth_args: List[str] = []
    if cookies_from_browser:
        auth_args += ["--cookies-from-browser", cookies_from_browser]
    elif cookie:
        auth_args += ["--add-header", f"Cookie: {cookie}"]

    # 1. Metadata
    meta_proc = subprocess.run(
        [ytdlp_bin, "--dump-json", "--no-playlist", *auth_args, target],
        capture_output=True, text=True, timeout=60,
    )
    if meta_proc.returncode != 0:
        raise RuntimeError(f"yt-dlp metadata failed: {meta_proc.stderr.strip()[:400]}")
    meta = json.loads(meta_proc.stdout.splitlines()[0])
    vid = str(meta.get("id") or "media")

    info = {
        "source": "ytdlp",
        "id": vid,
        "title": meta.get("title"),
        "author": meta.get("uploader") or meta.get("channel"),
        "duration": meta.get("duration"),
        "description": (meta.get("description") or "")[:1000],
        "stats": {
            "view": meta.get("view_count"),
            "like": meta.get("like_count"),
            "comment": meta.get("comment_count"),
        },
        "subtitle_path": None,
        "audio_path": None,
        "video_path": None,
    }

    if mode == "info":
        return info, warnings

    # 2. Subtitles first
    if mode in ("auto", "sub"):
        sub_tpl = os.path.join(out_dir, f"{vid}.%(ext)s")
        subprocess.run(
            [
                ytdlp_bin, "--no-playlist", "--write-sub", "--write-auto-sub",
                "--sub-lang", "zh-Hans,zh-CN,zh,en", "--convert-subs", "srt",
                "--skip-download", "-o", sub_tpl, *auth_args, target,
            ],
            capture_output=True, text=True, timeout=90,
        )
        subs = sorted(glob.glob(os.path.join(out_dir, f"{vid}*.srt")))
        if subs:
            cleaned = os.path.join(out_dir, f"{vid}.clean.txt")
            info["subtitle_path"] = clean_subtitle_file(subs[0], cleaned)
            return info, warnings
        warnings.append("no_subtitle_found_via_ytdlp")

    # 3. Audio / Video fallback
    if mode == "audio":
        tpl = os.path.join(out_dir, f"{vid}.%(ext)s")
        proc = subprocess.run(
            [ytdlp_bin, "--no-playlist", "-f", "bestaudio/worst", "-o", tpl, *auth_args, target],
            capture_output=True, text=True, timeout=300,
        )
        if proc.returncode == 0:
            files = sorted(
                p for p in glob.glob(os.path.join(out_dir, f"{vid}.*"))
                if os.path.splitext(p)[1].lower() in AUDIO_EXTS
            )
            if files:
                info["audio_path"] = files[0]
        return info, warnings

    if mode in ("auto", "video", "frames"):
        tpl = os.path.join(out_dir, f"{vid}.%(ext)s")
        fmt = f"best[height<={max_height}][ext=mp4]/worst[ext=mp4]/worst"
        proc = subprocess.run(
            [ytdlp_bin, "--no-playlist", "-f", fmt, "-o", tpl, *auth_args, target],
            capture_output=True, text=True, timeout=600,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"yt-dlp download failed: {proc.stderr.strip()[:400]}")
        files = sorted(
            p for p in glob.glob(os.path.join(out_dir, f"{vid}.*"))
            if os.path.splitext(p)[1].lower() in VIDEO_EXTS
        )
        if files:
            info["video_path"] = files[0]

    return info, warnings


def classify_error(msg: str) -> str:
    low = msg.lower()
    if "cookie" in low or "login" in low or "sign in" in low or "401" in low:
        return "need_cookie"
    if "drm" in low or "paywall" in low or "private" in low or "members-only" in low:
        return "drm_or_paywalled"
    if "not allowed by policy" in low or "urlopen error" in low or "timed out" in low or "403" in low:
        return "network_blocked"
    return "fetch_error"


def main() -> int:
    parser = argparse.ArgumentParser(description="Unified platform-agnostic media fetcher.")
    parser.add_argument("target", help="URL, BV ID, or local file path")
    parser.add_argument("--out-dir", default=".", help="Output directory for temp artifacts")
    parser.add_argument(
        "--mode", default="auto",
        choices=["auto", "info", "sub", "audio", "video", "frames"],
        help="Fetch strategy (default: auto)",
    )
    parser.add_argument("--page", type=int, default=1, help="Multi-part video page (1-based)")
    parser.add_argument("--max-height", type=int, default=360, help="Max video height (default: 360)")
    parser.add_argument("--cookie", default="", help="Optional Cookie header string")
    parser.add_argument("--cookies-from-browser", default="", help="Browser name for yt-dlp cookies")
    parser.add_argument("--with-frames", action="store_true", help="Extract scene-change keyframes + contact sheet")
    parser.add_argument("--max-frames", type=int, default=12, help="Max extracted keyframes")
    parser.add_argument("--scene-threshold", type=float, default=0.3, help="Scene change threshold (0-1)")
    parser.add_argument("--range", dest="time_range", default="", help="Audio clip range, e.g. 00:00-05:00")
    parser.add_argument("--allow-full-video", action="store_true", help="Allow direct full-video reading even when > limit")
    parser.add_argument("--max-direct-video-sec", type=int, default=300, help="Full-video guard threshold in seconds (default: 300)")
    args = parser.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    tools = detect_tools()
    warnings: List[str] = []
    info: dict = {}

    # --- Adapter Routing ---
    if os.path.exists(args.target):
        ext = os.path.splitext(args.target)[1].lower()
        base = os.path.splitext(os.path.basename(args.target))[0]
        info = {
            "source": "local",
            "id": base,
            "title": os.path.basename(args.target),
            "author": None,
            "duration": probe_duration(args.target, tools.get("ffprobe")),
            "description": None,
            "stats": {},
            "subtitle_path": None,
            "audio_path": None,
            "video_path": None,
        }
        if ext in SUB_EXTS:
            cleaned = os.path.join(args.out_dir, f"{base}.clean.txt")
            info["subtitle_path"] = clean_subtitle_file(args.target, cleaned)
        elif ext in AUDIO_EXTS:
            info["audio_path"] = os.path.abspath(args.target)
        else:
            info["video_path"] = os.path.abspath(args.target)
    elif is_direct_media_url(args.target):
        parsed_path = urllib.parse.urlparse(args.target).path
        filename = os.path.basename(parsed_path) or "media"
        ext = os.path.splitext(filename)[1].lower()
        dest = os.path.join(args.out_dir, filename)
        req = urllib.request.Request(args.target, headers={"User-Agent": bili_adapter.DEFAULT_UA})
        with urllib.request.urlopen(req, timeout=90) as resp, open(dest, "wb") as f:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                f.write(chunk)
        info = {
            "source": "direct_url",
            "id": os.path.splitext(filename)[0],
            "title": filename,
            "author": None,
            "duration": probe_duration(dest, tools.get("ffprobe")),
            "description": None,
            "stats": {},
            "subtitle_path": None,
            "audio_path": None,
            "video_path": None,
        }
        if ext in SUB_EXTS:
            cleaned = os.path.join(args.out_dir, f"{info['id']}.clean.txt")
            info["subtitle_path"] = clean_subtitle_file(dest, cleaned)
        elif ext in AUDIO_EXTS:
            info["audio_path"] = dest
        else:
            info["video_path"] = dest
    elif bili_adapter.matches(args.target):
        info, w = bili_adapter.fetch(
            args.target, args.out_dir, mode=args.mode, page=args.page,
            max_height=args.max_height, cookie=args.cookie,
        )
        warnings.extend(w)
        if info.get("subtitle_path"):
            cleaned = os.path.join(args.out_dir, f"{info['id']}.clean.txt")
            info["subtitle_path"] = clean_subtitle_file(info["subtitle_path"], cleaned)
    elif tools.get("yt_dlp"):
        info, w = fetch_ytdlp(
            args.target, args.out_dir, tools["yt_dlp"], mode=args.mode,
            max_height=args.max_height, cookie=args.cookie,
            cookies_from_browser=args.cookies_from_browser,
        )
        warnings.extend(w)
    else:
        print(json.dumps({
            "error_code": "tool_missing",
            "error": "No matching built-in adapter and yt-dlp is not installed.",
            "suggestion": "Install yt-dlp (e.g. brew install yt-dlp) or add a site adapter under scripts/adapters/.",
        }, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1

    # --- Token-Aware Post-Processing ---
    artifacts: Dict[str, object] = {
        "subtitle_path": info.get("subtitle_path"),
        "transcript_path": None,
        "audio_path": info.get("audio_path"),
        "video_path": info.get("video_path"),
        "contact_sheets": [],
        "frame_paths": [],
    }

    # Extract compressed audio when no subtitle and video exists
    ffmpeg = tools.get("ffmpeg")
    if (
        not artifacts["subtitle_path"]
        and not artifacts["audio_path"]
        and artifacts["video_path"]
        and ffmpeg
        and args.mode in ("auto", "audio")
    ):
        dest_audio = os.path.join(args.out_dir, f"{info['id']}.mp3")
        extracted = extract_audio(artifacts["video_path"], dest_audio, ffmpeg, args.time_range or None)
        if extracted:
            artifacts["audio_path"] = extracted
        else:
            warnings.append("audio_extraction_failed")

    # Local ASR if available and no subtitle yet
    if (
        not artifacts["subtitle_path"]
        and artifacts["audio_path"]
        and args.mode in ("auto", "audio")
    ):
        asr_txt = run_local_asr(str(artifacts["audio_path"]), args.out_dir, tools)
        if asr_txt:
            artifacts["transcript_path"] = asr_txt

    # Optional scene-change keyframes + contact sheet
    if (args.with_frames or args.mode == "frames") and artifacts["video_path"] and ffmpeg:
        frame_res = extract_scene_frames(
            str(artifacts["video_path"]), args.out_dir, info["id"], ffmpeg,
            max_frames=args.max_frames, scene_threshold=args.scene_threshold,
        )
        artifacts["frame_paths"] = frame_res["frame_paths"]
        artifacts["contact_sheets"] = frame_res["contact_sheets"]

    # Determine recommended strategy & enforce full-video token guard
    duration = info.get("duration") or 0
    full_video_allowed = args.allow_full_video or (0 < duration <= args.max_direct_video_sec)
    if args.mode == "info":
        strategy = "info_only"
    elif artifacts["subtitle_path"]:
        strategy = "subtitle+frames" if artifacts["contact_sheets"] else "subtitle"
    elif artifacts["transcript_path"]:
        strategy = "transcript+frames" if artifacts["contact_sheets"] else "transcript"
    elif artifacts["contact_sheets"] and artifacts["audio_path"]:
        strategy = "audio+frames"
    elif artifacts["contact_sheets"]:
        strategy = "frames"
    elif artifacts["audio_path"]:
        strategy = "audio"
    elif artifacts["video_path"] and full_video_allowed:
        strategy = "video"
    else:
        strategy = "video_guarded"
        warnings.append(
            f"full_video_guard_triggered (duration={duration}s > {args.max_direct_video_sec}s; "
            f"use --with-frames, --range, or --allow-full-video)"
        )

    output = {
        "source": info.get("source"),
        "id": info.get("id"),
        "title": info.get("title"),
        "author": info.get("author"),
        "duration": info.get("duration"),
        "description": info.get("description"),
        "stats": info.get("stats") or {},
        "artifacts": artifacts,
        "strategy_used": strategy,
        "full_video_allowed": full_video_allowed,
        "tools_detected": {k: bool(v) for k, v in tools.items()},
        "warnings": warnings,
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        msg = str(exc)
        print(json.dumps({
            "error_code": classify_error(msg),
            "error": msg,
        }, ensure_ascii=False, indent=2), file=sys.stderr)
        sys.exit(1)
