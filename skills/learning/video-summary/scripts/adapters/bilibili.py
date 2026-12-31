"""Zero-dependency Bilibili adapter (metadata, public subtitles, low-res MP4)."""

import json
import os
import re
import urllib.request
from typing import Dict, Optional, Tuple

DEFAULT_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def matches(target: str) -> bool:
    return bool(
        re.search(r"BV[0-9A-Za-z]{10}", target)
        or "bilibili.com" in target
        or "b23.tv" in target
    )


def _headers(referer: str, cookie: str = "") -> Dict[str, str]:
    h = {"User-Agent": DEFAULT_UA, "Referer": referer}
    if cookie:
        h["Cookie"] = cookie
    return h


def _get_json(url: str, headers: Dict[str, str], timeout: int = 20) -> dict:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _resolve_bvid(target: str, cookie: str = "") -> str:
    m = re.search(r"(BV[0-9A-Za-z]{10})", target)
    if m:
        return m.group(1)
    if "b23.tv" in target or target.startswith("http"):
        req = urllib.request.Request(
            target, headers=_headers("https://www.bilibili.com/", cookie)
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            final_url = resp.geturl()
        m = re.search(r"(BV[0-9A-Za-z]{10})", final_url)
        if m:
            return m.group(1)
    raise ValueError(f"Could not extract BV ID from: {target}")


def _fmt_ts(seconds: float) -> str:
    total = int(seconds)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def _download(url: str, dest: str, headers: Dict[str, str], timeout: int = 90) -> int:
    req = urllib.request.Request(url, headers=headers)
    written = 0
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, "wb") as f:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            f.write(chunk)
            written += len(chunk)
    return written


def fetch(
    target: str,
    out_dir: str,
    mode: str = "auto",
    page: int = 1,
    max_height: int = 360,
    cookie: str = "",
) -> Tuple[dict, list]:
    """Return (normalized_info_dict, warnings_list)."""
    warnings = []
    bvid = _resolve_bvid(target, cookie)
    referer = f"https://www.bilibili.com/video/{bvid}/"
    headers = _headers(referer, cookie)

    view_url = f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}"
    view_resp = _get_json(view_url, headers)
    if view_resp.get("code") != 0:
        raise RuntimeError(f"bilibili view API error ({view_resp.get('code')}): {view_resp.get('message')}")

    data = view_resp["data"]
    pages = data.get("pages") or []
    idx = max(0, min(page - 1, len(pages) - 1)) if pages else 0
    cid = pages[idx]["cid"] if pages else data["cid"]
    duration = pages[idx]["duration"] if pages else data.get("duration", 0)
    part_title = pages[idx].get("part", "") if pages else ""

    info = {
        "source": "bilibili",
        "id": f"{bvid}_p{page}" if len(pages) > 1 else bvid,
        "bvid": bvid,
        "cid": cid,
        "title": data.get("title"),
        "part_title": part_title,
        "author": (data.get("owner") or {}).get("name"),
        "duration": duration,
        "description": data.get("desc"),
        "stats": data.get("stat") or {},
        "subtitle_path": None,
        "video_path": None,
    }

    # Try public CC subtitles
    sub_list = (data.get("subtitle") or {}).get("list") or []
    if sub_list:
        sub_item = sub_list[0]
        sub_url = sub_item.get("subtitle_url", "")
        if sub_url.startswith("//"):
            sub_url = "https:" + sub_url
        if sub_url:
            try:
                sub_json = _get_json(sub_url, headers)
                body = sub_json.get("body") or []
                sub_path = os.path.join(out_dir, f"{info['id']}.raw_sub.txt")
                prev = ""
                with open(sub_path, "w", encoding="utf-8") as f:
                    for line in body:
                        content = str(line.get("content", "")).strip()
                        if not content or content == prev:
                            continue
                        prev = content
                        start = _fmt_ts(line.get("from", 0))
                        f.write(f"[{start}] {content}\n")
                info["subtitle_path"] = sub_path
                info["subtitle_lang"] = sub_item.get("lan_doc") or sub_item.get("lan")
            except Exception as exc:
                warnings.append(f"subtitle download failed: {exc}")
    else:
        if not cookie:
            warnings.append("no_public_subtitle (pass --cookie if AI subtitle requires login)")

    need_video = mode in ("video", "frames", "audio") or (
        mode == "auto" and not info["subtitle_path"]
    )
    if mode == "info":
        need_video = False

    if need_video:
        qn = 16 if max_height <= 360 else (32 if max_height <= 480 else 64)
        play_url = (
            f"https://api.bilibili.com/x/player/playurl"
            f"?bvid={bvid}&cid={cid}&qn={qn}&fnval=1"
        )
        play_resp = _get_json(play_url, headers)
        if play_resp.get("code") != 0:
            raise RuntimeError(f"bilibili playurl API error ({play_resp.get('code')}): {play_resp.get('message')}")
        durl = (play_resp.get("data") or {}).get("durl") or []
        if not durl:
            raise RuntimeError("no MP4 stream returned (may require login or be DRM/paywalled)")
        video_path = os.path.join(out_dir, f"{info['id']}.mp4")
        _download(durl[0]["url"], video_path, headers)
        info["video_path"] = video_path
        info["quality"] = (play_resp.get("data") or {}).get("quality")

    return info, warnings
