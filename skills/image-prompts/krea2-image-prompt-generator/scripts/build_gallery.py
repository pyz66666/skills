#!/usr/bin/env python3
"""Scan the gallery directory (or specified dir) and build a static HTML prompt gallery."""

import argparse
import json
import os
import struct
import sys
import urllib.parse
import zlib
from datetime import datetime
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

DEFAULT_ROOT = Path(os.environ.get("KREA_GALLERY", Path.home() / "Pictures" / "Krea"))


def read_png_text_chunks(png_path: Path) -> dict[str, str]:
    data = png_path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return {}
    pos = 8
    chunks: dict[str, str] = {}
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk_data = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"tEXt" and b"\x00" in chunk_data:
            k, v = chunk_data.split(b"\x00", 1)
            chunks[k.decode("latin-1", errors="replace")] = v.decode("utf-8", errors="replace")
        elif ctype == b"zTXt" and b"\x00" in chunk_data:
            k, rest = chunk_data.split(b"\x00", 1)
            if rest and rest[0] == 0:
                chunks[k.decode("latin-1", errors="replace")] = zlib.decompress(rest[1:]).decode("utf-8", errors="replace")
        elif ctype == b"iTXt":
            parts = chunk_data.split(b"\x00", 5)
            if len(parts) == 6:
                k = parts[0].decode("latin-1", errors="replace")
                comp_flag = parts[1][:1]
                text_bytes = parts[5]
                if comp_flag == b"\x01":
                    text_bytes = zlib.decompress(text_bytes)
                chunks[k] = text_bytes.decode("utf-8", errors="replace")
        if ctype == b"IEND":
            break
    return chunks


def find_connected_nodes(api_wf: dict) -> set[str]:
    """Trace backwards from SaveImage / PreviewImage nodes to find actually executed nodes."""
    roots = [
        nid
        for nid, node in api_wf.items()
        if isinstance(node, dict) and node.get("class_type") in {"SaveImage", "PreviewImage"}
    ]
    visited: set[str] = set()
    stack = list(roots)
    while stack:
        nid = stack.pop()
        if nid in visited or nid not in api_wf:
            continue
        visited.add(nid)
        inputs = api_wf[nid].get("inputs", {})
        if isinstance(inputs, dict):
            for val in inputs.values():
                if isinstance(val, list) and len(val) >= 1 and isinstance(val[0], (str, int)):
                    stack.append(str(val[0]))
    return visited


def extract_metadata(png_path: Path, root: Path) -> dict:
    rel = png_path.relative_to(root)
    rel_url = "/".join(urllib.parse.quote(part) for part in rel.parts)
    folder = str(rel.parent).replace("\\", "/") if rel.parent != Path(".") else "根目录"
    stat = png_path.stat()
    mtime = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")

    chunks = read_png_text_chunks(png_path)
    api_wf = {}
    if "prompt" in chunks:
        try:
            api_wf = json.loads(chunks["prompt"])
        except Exception:
            api_wf = {}

    connected = find_connected_nodes(api_wf) if api_wf else set()
    active_prompts = []
    other_prompts = []
    loras = []
    seeds = []
    models = []

    for nid, node in (api_wf.items() if isinstance(api_wf, dict) else []):
        if not isinstance(node, dict):
            continue
        ctype = node.get("class_type", "")
        title = node.get("_meta", {}).get("title", "")
        inputs = node.get("inputs", {})
        is_active = (nid in connected) if connected else True

        if "CLIPTextEncode" in ctype or "PrimitiveString" in ctype:
            val = inputs.get("text") if "text" in inputs else inputs.get("value")
            if isinstance(val, str) and val.strip():
                is_neg = any(k in title.lower() for k in ("neg", "负面", "反向"))
                item = {"node_id": nid, "title": title, "text": val.strip(), "negative": is_neg}
                if is_active and not is_neg:
                    active_prompts.append(item)
                elif not is_neg:
                    other_prompts.append(item)

        if is_active and "Lora" in ctype:
            for k, v in inputs.items():
                if isinstance(v, dict) and v.get("on") and v.get("lora"):
                    loras.append({"name": Path(v["lora"]).stem, "path": v["lora"], "strength": v.get("strength")})
                elif k == "lora_name" and isinstance(v, str):
                    loras.append({"name": Path(v).stem, "path": v, "strength": inputs.get("strength_model")})

        if is_active:
            for mk in ("unet_name", "ckpt_name"):
                if mk in inputs and isinstance(inputs[mk], str):
                    models.append(inputs[mk])
            for sk in ("seed", "noise_seed"):
                if sk in inputs and isinstance(inputs[sk], int):
                    seeds.append(inputs[sk])

    primary_prompt = ""
    if active_prompts:
        primary_prompt = active_prompts[0]["text"]
    elif other_prompts:
        primary_prompt = other_prompts[0]["text"]

    return {
        "id": rel.as_posix(),
        "filename": png_path.name,
        "folder": folder,
        "src": rel_url,
        "mtime": mtime,
        "size_mb": round(stat.st_size / (1024 * 1024), 2),
        "prompt": primary_prompt,
        "loras": loras,
        "models": list(dict.fromkeys(models)),
        "seed": seeds[0] if seeds else None,
        "has_prompt": bool(primary_prompt),
    }


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>AI 跑图提示词画廊</title>
<style>
  :root {
    --bg: #0e1015;
    --panel: #161922;
    --card: #1c202b;
    --border: #2a3040;
    --text: #e8ecf4;
    --muted: #8e97ad;
    --accent: #6c8cff;
    --accent-soft: rgba(108, 140, 255, 0.14);
    --green: #38c985;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    background: var(--bg);
    color: var(--text);
  }
  header {
    position: sticky;
    top: 0;
    z-index: 20;
    background: rgba(14, 16, 21, 0.92);
    backdrop-filter: blur(10px);
    border-bottom: 1px solid var(--border);
    padding: 14px 24px;
  }
  .header-top {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    align-items: center;
    justify-content: space-between;
  }
  h1 {
    margin: 0;
    font-size: 18px;
    font-weight: 600;
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .stats {
    font-size: 12px;
    color: var(--muted);
    font-weight: 400;
  }
  .controls {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
  }
  input[type="search"] {
    background: var(--panel);
    border: 1px solid var(--border);
    color: var(--text);
    padding: 8px 12px;
    border-radius: 8px;
    width: 280px;
    font-size: 13px;
    outline: none;
  }
  input[type="search"]:focus { border-color: var(--accent); }
  label.toggle {
    font-size: 13px;
    color: var(--muted);
    display: flex;
    align-items: center;
    gap: 6px;
    cursor: pointer;
    user-select: none;
  }
  .filters {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 12px;
  }
  .pill {
    background: var(--panel);
    border: 1px solid var(--border);
    color: var(--muted);
    padding: 5px 12px;
    border-radius: 999px;
    font-size: 12px;
    cursor: pointer;
    transition: all 0.15s;
  }
  .pill:hover { color: var(--text); border-color: var(--accent); }
  .pill.active {
    background: var(--accent-soft);
    border-color: var(--accent);
    color: var(--text);
  }
  main {
    padding: 20px 24px 48px;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
    gap: 18px;
  }
  .card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    overflow: hidden;
    display: flex;
    flex-direction: column;
    transition: transform 0.15s, border-color 0.15s;
  }
  .card:hover { border-color: var(--accent); transform: translateY(-2px); }
  .thumb-wrap {
    position: relative;
    background: #090b0f;
    aspect-ratio: 3 / 4;
    overflow: hidden;
    cursor: zoom-in;
  }
  .thumb-wrap img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }
  .badge-folder {
    position: absolute;
    top: 10px;
    left: 10px;
    background: rgba(14, 16, 21, 0.78);
    backdrop-filter: blur(4px);
    color: #dfe6f5;
    font-size: 11px;
    padding: 3px 8px;
    border-radius: 6px;
    border: 1px solid rgba(255,255,255,0.12);
  }
  .card-body {
    padding: 12px 14px 14px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    flex: 1;
  }
  .card-title-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
  }
  .filename {
    font-size: 13px;
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .meta-line {
    font-size: 11px;
    color: var(--muted);
  }
  .tags {
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
  }
  .tag {
    font-size: 11px;
    background: var(--accent-soft);
    color: #b7c8ff;
    padding: 2px 7px;
    border-radius: 5px;
  }
  .prompt-preview {
    font-size: 12px;
    line-height: 1.5;
    color: #c5cde0;
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 10px;
    max-height: 92px;
    overflow: hidden;
    white-space: pre-wrap;
    word-break: break-word;
  }
  .prompt-empty {
    color: var(--muted);
    font-style: italic;
  }
  .card-actions {
    display: flex;
    gap: 8px;
    margin-top: auto;
  }
  button.btn {
    flex: 1;
    background: var(--panel);
    border: 1px solid var(--border);
    color: var(--text);
    padding: 7px 10px;
    border-radius: 7px;
    font-size: 12px;
    cursor: pointer;
    transition: all 0.15s;
  }
  button.btn:hover { border-color: var(--accent); background: var(--accent-soft); }
  button.btn.copied { border-color: var(--green); color: var(--green); }
  .modal {
    display: none;
    position: fixed;
    inset: 0;
    z-index: 50;
    background: rgba(8, 10, 14, 0.9);
    backdrop-filter: blur(6px);
    padding: 24px;
  }
  .modal.open { display: flex; align-items: center; justify-content: center; }
  .modal-box {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 14px;
    width: min(1220px, 100%);
    height: min(88vh, 880px);
    display: grid;
    grid-template-columns: 1.15fr 1fr;
    overflow: hidden;
  }
  @media (max-width: 900px) {
    .modal-box { grid-template-columns: 1fr; grid-template-rows: 45% 55%; }
  }
  .modal-img {
    background: #080a0d;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 16px;
    overflow: hidden;
  }
  .modal-img img {
    max-width: 100%;
    max-height: 100%;
    object-fit: contain;
    border-radius: 6px;
  }
  .modal-info {
    padding: 20px;
    display: flex;
    flex-direction: column;
    gap: 12px;
    overflow-y: auto;
    border-left: 1px solid var(--border);
  }
  .modal-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
  }
  .modal-prompt {
    flex: 1;
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px;
    font-size: 13px;
    line-height: 1.65;
    color: #dbe2f2;
    white-space: pre-wrap;
    word-break: break-word;
    overflow-y: auto;
  }
  .close-btn {
    background: var(--card);
    border: 1px solid var(--border);
    color: var(--text);
    padding: 6px 12px;
    border-radius: 8px;
    cursor: pointer;
  }
</style>
</head>
<body>
<header>
  <div class="header-top">
    <h1>AI 跑图提示词画廊 <span class="stats" id="stats"></span></h1>
    <div class="controls">
      <input type="search" id="search" placeholder="搜索提示词、LoRA、文件名..." />
      <label class="toggle"><input type="checkbox" id="onlyPrompt" /> 只看含提示词</label>
    </div>
  </div>
  <div class="filters" id="folderFilters"></div>
</header>
<main>
  <div class="grid" id="grid"></div>
</main>

<div class="modal" id="modal">
  <div class="modal-box">
    <div class="modal-img"><img id="modalImg" src="" alt="" /></div>
    <div class="modal-info">
      <div class="modal-header">
        <div>
          <div id="modalTitle" style="font-weight:600;font-size:15px;"></div>
          <div id="modalMeta" class="meta-line"></div>
        </div>
        <div style="display:flex;gap:8px;">
          <button class="btn" id="modalPrev">←</button>
          <button class="btn" id="modalNext">→</button>
          <button class="close-btn" id="modalClose">关闭</button>
        </div>
      </div>
      <div class="tags" id="modalTags"></div>
      <div class="modal-prompt" id="modalPrompt"></div>
      <div class="card-actions">
        <button class="btn" id="modalCopy">复制完整提示词</button>
      </div>
    </div>
  </div>
</div>

<script src="gallery_data.js"></script>
<script>
  const items = window.GALLERY_DATA || [];
  let activeFolder = "ALL";
  let filtered = [];
  let modalIdx = -1;

  const folders = ["ALL", ...new Set(items.map(i => i.folder))];
  const filtersEl = document.getElementById("folderFilters");
  const gridEl = document.getElementById("grid");
  const searchEl = document.getElementById("search");
  const onlyPromptEl = document.getElementById("onlyPrompt");
  const statsEl = document.getElementById("stats");

  function renderFilters() {
    filtersEl.innerHTML = "";
    folders.forEach(f => {
      const btn = document.createElement("button");
      btn.className = "pill" + (activeFolder === f ? " active" : "");
      btn.textContent = f === "ALL" ? `全部 (${items.length})` : f;
      btn.onclick = () => { activeFolder = f; renderFilters(); renderGrid(); };
      filtersEl.appendChild(btn);
    });
  }

  function copyText(text, btn) {
    if (!text) return;
    navigator.clipboard.writeText(text).then(() => {
      const old = btn.textContent;
      btn.textContent = "已复制 ✓";
      btn.classList.add("copied");
      setTimeout(() => { btn.textContent = old; btn.classList.remove("copied"); }, 1400);
    });
  }

  function openModal(idx) {
    modalIdx = idx;
    const item = filtered[idx];
    if (!item) return;
    document.getElementById("modalImg").src = item.src;
    document.getElementById("modalTitle").textContent = item.filename;
    document.getElementById("modalMeta").textContent =
      `${item.folder} · ${item.mtime} · ${item.size_mb} MB` + (item.seed ? ` · Seed: ${item.seed}` : "");
    const tagsEl = document.getElementById("modalTags");
    tagsEl.innerHTML = item.loras.map(l => `<span class="tag">${l.name} (${l.strength ?? "?"})</span>`).join("");
    document.getElementById("modalPrompt").textContent = item.prompt || "（该图片未包含 ComfyUI 提示词元数据）";
    const copyBtn = document.getElementById("modalCopy");
    copyBtn.onclick = () => copyText(item.prompt, copyBtn);
    document.getElementById("modal").classList.add("open");
  }

  function renderGrid() {
    const q = searchEl.value.trim().toLowerCase();
    const onlyP = onlyPromptEl.checked;
    filtered = items.filter(i => {
      if (activeFolder !== "ALL" && i.folder !== activeFolder) return false;
      if (onlyP && !i.has_prompt) return false;
      if (!q) return true;
      const hay = [i.filename, i.folder, i.prompt, ...i.loras.map(l => l.path)].join(" ").toLowerCase();
      return hay.includes(q);
    });
    statsEl.textContent = `显示 ${filtered.length} / ${items.length} 张`;
    gridEl.innerHTML = "";
    filtered.forEach((item, idx) => {
      const card = document.createElement("div");
      card.className = "card";

      const thumb = document.createElement("div");
      thumb.className = "thumb-wrap";
      thumb.onclick = () => openModal(idx);
      thumb.innerHTML = `<img loading="lazy" src="${item.src}" alt="${item.filename}" /><span class="badge-folder">${item.folder}</span>`;

      const body = document.createElement("div");
      body.className = "card-body";
      const loraHtml = item.loras.slice(0, 3).map(l => `<span class="tag">${l.name} (${l.strength ?? "?"})</span>`).join("");
      const previewText = item.prompt ? item.prompt.slice(0, 180) + (item.prompt.length > 180 ? "..." : "") : "（无提示词元数据）";
      body.innerHTML = `
        <div class="card-title-row">
          <div class="filename" title="${item.filename}">${item.filename}</div>
          <div class="meta-line">${item.mtime}</div>
        </div>
        ${loraHtml ? `<div class="tags">${loraHtml}</div>` : ""}
        <div class="prompt-preview ${item.prompt ? "" : "prompt-empty"}"></div>
      `;
      body.querySelector(".prompt-preview").textContent = previewText;

      const actions = document.createElement("div");
      actions.className = "card-actions";
      const btnView = document.createElement("button");
      btnView.className = "btn";
      btnView.textContent = "大图与完整提示词";
      btnView.onclick = () => openModal(idx);

      const btnCopy = document.createElement("button");
      btnCopy.className = "btn";
      btnCopy.textContent = "复制提示词";
      btnCopy.disabled = !item.prompt;
      btnCopy.onclick = () => copyText(item.prompt, btnCopy);

      actions.append(btnView, btnCopy);
      body.appendChild(actions);
      card.append(thumb, body);
      gridEl.appendChild(card);
    });
  }

  document.getElementById("modalClose").onclick = () => document.getElementById("modal").classList.remove("open");
  document.getElementById("modal").onclick = (e) => {
    if (e.target.id === "modal") document.getElementById("modal").classList.remove("open");
  };
  document.getElementById("modalPrev").onclick = () => { if (modalIdx > 0) openModal(modalIdx - 1); };
  document.getElementById("modalNext").onclick = () => { if (modalIdx < filtered.length - 1) openModal(modalIdx + 1); };
  document.addEventListener("keydown", (e) => {
    if (!document.getElementById("modal").classList.contains("open")) return;
    if (e.key === "Escape") document.getElementById("modal").classList.remove("open");
    if (e.key === "ArrowLeft" && modalIdx > 0) openModal(modalIdx - 1);
    if (e.key === "ArrowRight" && modalIdx < filtered.length - 1) openModal(modalIdx + 1);
  });

  searchEl.oninput = renderGrid;
  onlyPromptEl.onchange = renderGrid;
  renderFilters();
  renderGrid();
</script>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description="Build local HTML prompt gallery from ComfyUI PNGs")
    parser.add_argument("root", nargs="?", default=str(DEFAULT_ROOT), help=f"Image directory (default: {DEFAULT_ROOT})")
    args = parser.parse_args()

    root = Path(args.root)
    if not root.is_dir():
        raise FileNotFoundError(f"Directory not found: {root}")

    pngs = sorted(root.rglob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
    records = [extract_metadata(p, root) for p in pngs]

    (root / "gallery_data.js").write_text(
        "window.GALLERY_DATA = " + json.dumps(records, ensure_ascii=False, indent=2) + ";\n",
        encoding="utf-8",
    )
    (root / "index.html").write_text(HTML_TEMPLATE, encoding="utf-8")

    with_prompt = sum(1 for r in records if r["has_prompt"])
    print(json.dumps({"root": str(root), "total_images": len(records), "with_prompt": with_prompt, "gallery": str(root / "index.html")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
