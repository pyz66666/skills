---
name: video-summary
description: >-
  Use this skill when the user shares any video/audio link (Bilibili, YouTube, or any
  platform supported by yt-dlp/adapters), direct media URL, or local video/audio/subtitle
  file and asks to watch, read, summarize, transcribe, or turn it into study notes.
---

# Video Summary Skill (Platform-Agnostic & Token-Aware)

Fetch context from any video source using a single unified script (strictly ordered from lowest token cost to highest), then classify the video type and output a **standalone HTML document**.

## Step 1: Fetch Context via `fetch_media.py`

Script: [fetch_media.py](./scripts/fetch_media.py) (with site adapters under [scripts/adapters/](./scripts/adapters/)).

```bash
python3 -B ./scripts/fetch_media.py "<URL_BVID_OR_LOCAL_PATH>" --out-dir "<SCRATCH_DIR>"
```

- Always run sandboxed first for local files; for remote URLs blocked by sandbox network policy, retry the single script call with `BypassSandbox: true`.
- Adapter priority (platform-agnostic): `local` → `direct_url` → site adapter (e.g. `adapters/bilibili.py`) → `yt-dlp`.
- Key flags:
  - `--mode auto|info|sub|audio|video|frames` (default `auto`: metadata → cleaned subtitle → local Whisper ASR / compressed mono audio)
  - `--with-frames`: run `ffmpeg` scene-change detection and pack keyframes into 2x3 contact sheets (use when hard subtitles, slides, code, or visuals matter)
  - `--range START-END`: clip audio segment (e.g. `00:00-05:00`) for long videos
  - `--allow-full-video`: override the default 5-minute full-MP4 token guard
  - `--cookie` / `--cookies-from-browser`: optional login context
  - `--page N`: select part `N` for multi-part videos

## Step 2: Read Only the Token-Optimal Artifacts

Inspect `strategy_used` and `artifacts` from the JSON output and read with `read_file` in this priority:

1. `subtitle_path` / `transcript_path` (cheapest — cleaned deduplicated text)
2. `audio_path` (when no subtitle/ASR transcript exists)
3. `contact_sheets` (compact visual grids when `--with-frames` was used)
4. `video_path` **only** if `full_video_allowed` is `true` (default `<= 300s`) or the user explicitly asked to watch the full video

If `error_code` is returned (`tool_missing`, `need_cookie`, `drm_or_paywalled`, `network_blocked`), report the exact reason and suggested next step instead of guessing.

## Step 3: Auto-Classify Video Type

Choose the matching type based on the user's prompt first, otherwise infer from the fetched content:

1. **学习类（Study / Tutorial）**
   - Focus on **key nodes (关键节点)** and **timeline (时间轴)**.
   - Structure each node with: `data-time-sec` (seconds integer), formatted timestamp (`MM:SS` or `HH:MM:SS`), node title, and concise explanation of what is learned/done there.
   - Include clickable jump links where the platform URL supports it (e.g. Bilibili `?t=<sec>`, YouTube `&t=<sec>s`) and keep clean semantic attributes (`class="timeline-item"`, `data-time-sec="<sec>"`) so a future browser extension can hook into them directly.

2. **英语类（English Learning）**
   - Triggered when the video is clearly English learning or the user's prompt mentions English learning.
   - Display the **exact English original text (英文原文)** paired with its **recitation/reading timestamp (朗诵/对应时间节点)** (e.g. `00:02 – 00:16`).
   - Optionally attach Chinese reference translation or key vocabulary underneath when helpful, without hiding or replacing the English original + timestamps.

3. **知识类（Knowledge / Explainer）**
   - **Summary only (仅做总结)**: one-sentence core takeaway + concise bulleted summary points.
   - Keep it tight and scannable; do not pad with filler sections or unnecessary vocabulary/argument trees.

4. **观点类（Opinion / Essay）**
   - When the video expresses an argument or viewpoint, build a **detailed argument structure (详细结构)**:
     - 核心论点（Thesis）
     - 分论点与逻辑推进（Supporting Points & Reasoning Chain）
     - 论据 / 案例 / 引用（Evidence & Examples）
     - 前提、反方视角或局限（Counterpoints / Caveats, only if discussed in the video）
     - 最终结论（Conclusion）

## Step 4: Output as a Standalone HTML Document

For **all 4 types**, generate a single self-contained `.html` file (inline CSS, no external CDN dependencies, clean readable typography, light theme, responsive layout) saved to the conversation artifact directory (or a user-specified directory) and link it in the reply.

- **Required header metadata**: video title, author/channel, source URL/ID, duration, detected type badge, and `strategy_used`.
- **Browser-extension readiness**: store `data-source`, `data-video-id`, and `data-time-sec="<seconds>"` on timeline/segment elements so a future extension can parse nodes and seek the player automatically.
- **Accuracy rule**: only include timestamps, quotes, English text, and arguments directly observed in the fetched artifacts. Never invent missing details.
- **Reply rule**: keep the chat reply concise — report the detected type, provide the clickable `file://` link to the generated `.html` file, and mention temporary media file paths so the user can ask to keep or delete them.
