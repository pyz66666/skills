#!/usr/bin/env python3
"""Lightweight CLI client for ComfyUI HTTP API (stdlib only, low-token output)."""

import argparse
import json
import mimetypes
import os
import random
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

SKILL_DIR = Path(__file__).resolve().parent.parent
WORKFLOWS_DIR = SKILL_DIR / "workflows"
COMFY_ROOT = Path(os.environ.get("COMFYUI_ROOT", str(Path.home() / "ComfyUI")))
COMFY_WORKFLOWS_DIR = COMFY_ROOT / "user" / "default" / "workflows"
DEFAULT_URL = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188")

EDITABLE_HINTS = {
    "CLIPTextEncode",
    "CLIPTextEncodeSDXL",
    "KSampler",
    "KSamplerAdvanced",
    "SamplerCustom",
    "EmptyLatentImage",
    "EmptySD3LatentImage",
    "LoadImage",
    "CheckpointLoaderSimple",
    "UNETLoader",
    "LoraLoader",
    "ImageScale",
    "ImageScaleBy",
    "ImageUpscaleWithModel",
    "UpscaleModelLoader",
    "SaveImage",
}


def http_json(url: str, method: str = "GET", payload: dict | None = None, timeout: int = 30):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def upload_image(base_url: str, image_path: Path, subfolder: str = "", overwrite: bool = True) -> dict:
    boundary = f"----ComfyCLI{uuid.uuid4().hex}"
    mime_type = mimetypes.guess_type(str(image_path))[0] or "application/octet-stream"
    file_bytes = image_path.read_bytes()

    parts = []
    if subfolder:
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="subfolder"\r\n\r\n'
            f"{subfolder}\r\n".encode("utf-8")
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="overwrite"\r\n\r\n'
            f"{'true' if overwrite else 'false'}\r\n"
        ).encode("utf-8")
    )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="image"; filename="{image_path.name}"\r\n'
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)

    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/upload/image",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def resolve_workflow(name_or_path: str) -> Path:
    p = Path(name_or_path)
    if p.is_file():
        return p
    candidate = WORKFLOWS_DIR / name_or_path
    if candidate.is_file():
        return candidate
    if not name_or_path.endswith(".json"):
        candidate_json = WORKFLOWS_DIR / f"{name_or_path}.json"
        if candidate_json.is_file():
            return candidate_json
    raise FileNotFoundError(f"Workflow not found: {name_or_path} (checked {WORKFLOWS_DIR})")


def load_api_workflow(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "nodes" in data and isinstance(data["nodes"], list):
        raise ValueError(
            f"'{path.name}' is in ComfyUI UI format, not API format. "
            "In ComfyUI, enable Dev Mode (Settings -> Enable Dev mode Options) and use 'Save (API Format)'."
        )
    if not isinstance(data, dict):
        raise ValueError(f"Invalid workflow JSON in {path}")
    return data


def parse_value(raw: str):
    low = raw.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        pass
    if (raw.startswith("{") and raw.endswith("}")) or (raw.startswith("[") and raw.endswith("]")):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            pass
    return raw


def cmd_status(args):
    base = args.url.rstrip("/")
    stats = http_json(f"{base}/system_stats")
    queue = http_json(f"{base}/queue")
    sys_info = stats.get("system", {})
    devices = stats.get("devices", [])
    dev_summary = [
        {
            "name": d.get("name"),
            "vram_free_gb": round(d.get("vram_free", 0) / (1024**3), 2),
            "vram_total_gb": round(d.get("vram_total", 0) / (1024**3), 2),
        }
        for d in devices
    ]
    out = {
        "url": base,
        "comfyui_version": sys_info.get("comfyui_version"),
        "devices": dev_summary,
        "queue_running": len(queue.get("queue_running", [])),
        "queue_pending": len(queue.get("queue_pending", [])),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))


def cmd_models(args):
    base = args.url.rstrip("/")
    models = http_json(f"{base}/models/{urllib.parse.quote(args.type)}")
    if args.filter:
        kw = args.filter.lower()
        models = [m for m in models if kw in m.lower()]
    print(json.dumps({"type": args.type, "count": len(models), "models": models}, ensure_ascii=False, indent=2))


def detect_format(path: Path) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("nodes"), list):
            return "UI"
        if isinstance(data, dict):
            return "API"
    except Exception:
        return "INVALID"
    return "OTHER"


def cmd_list(_args):
    WORKFLOWS_DIR.mkdir(parents=True, exist_ok=True)
    skill_items = [
        {"name": f.stem, "format": detect_format(f), "file": str(f)}
        for f in sorted(WORKFLOWS_DIR.rglob("*.json"))
        if f.name != ".index.json"
    ]
    comfy_items = []
    if COMFY_WORKFLOWS_DIR.is_dir():
        comfy_items = [
            {"name": str(f.relative_to(COMFY_WORKFLOWS_DIR)), "format": detect_format(f), "file": str(f)}
            for f in sorted(COMFY_WORKFLOWS_DIR.rglob("*.json"))
            if f.name != ".index.json"
        ]
    print(
        json.dumps(
            {
                "skill_workflows": skill_items,
                "comfyui_workflows_dir": str(COMFY_WORKFLOWS_DIR),
                "comfyui_workflows": comfy_items,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def cmd_inspect(args):
    path = resolve_workflow(args.workflow)
    wf = load_api_workflow(path)
    summary = []
    for nid, node in wf.items():
        if not isinstance(node, dict):
            continue
        ctype = node.get("class_type", "")
        title = node.get("_meta", {}).get("title", "")
        inputs = node.get("inputs", {})
        scalar_inputs = {k: v for k, v in inputs.items() if not isinstance(v, list)}
        if args.all or ctype in EDITABLE_HINTS or "SeedVR" in ctype or "Upscale" in ctype or "Sampler" in ctype:
            summary.append({
                "id": nid,
                "class_type": ctype,
                "title": title,
                "inputs": scalar_inputs,
            })
    print(json.dumps({"workflow": path.name, "nodes": summary}, ensure_ascii=False, indent=2))


def cmd_upload(args):
    p = Path(args.image)
    if not p.is_file():
        raise FileNotFoundError(f"Image not found: {p}")
    res = upload_image(args.url, p, subfolder=args.subfolder or "")
    print(json.dumps(res, ensure_ascii=False, indent=2))


def apply_convenience_overrides(wf: dict, args, uploaded_name: str | None):
    if uploaded_name:
        for node in wf.values():
            if isinstance(node, dict) and node.get("class_type") == "LoadImage":
                node.setdefault("inputs", {})["image"] = uploaded_name
                break

    if args.prompt is not None or args.negative is not None:
        clip_nodes = [
            (nid, node)
            for nid, node in wf.items()
            if isinstance(node, dict) and "CLIPTextEncode" in node.get("class_type", "")
        ]
        for nid, node in clip_nodes:
            title = node.get("_meta", {}).get("title", "").lower()
            inputs = node.setdefault("inputs", {})
            if args.negative is not None and ("neg" in title or "负面" in title or "反向" in title):
                inputs["text"] = args.negative
            elif args.prompt is not None and not ("neg" in title or "负面" in title or "反向" in title):
                inputs["text"] = args.prompt

    if args.seed is not None:
        seed_val = random.randint(1, 2**31 - 1) if args.seed < 0 else args.seed
        for node in wf.values():
            if isinstance(node, dict) and isinstance(node.get("inputs"), dict):
                if "seed" in node["inputs"] and not isinstance(node["inputs"]["seed"], list):
                    node["inputs"]["seed"] = seed_val
                elif "noise_seed" in node["inputs"] and not isinstance(node["inputs"]["noise_seed"], list):
                    node["inputs"]["noise_seed"] = seed_val

    if args.width is not None or args.height is not None:
        for node in wf.values():
            if isinstance(node, dict) and "LatentImage" in node.get("class_type", ""):
                inputs = node.setdefault("inputs", {})
                if args.width is not None and "width" in inputs:
                    inputs["width"] = args.width
                if args.height is not None and "height" in inputs:
                    inputs["height"] = args.height


def cmd_run(args):
    base = args.url.rstrip("/")
    path = resolve_workflow(args.workflow)
    wf = load_api_workflow(path)

    uploaded_name = None
    if args.image:
        img_path = Path(args.image)
        if img_path.is_file():
            up = upload_image(base, img_path)
            uploaded_name = up.get("name")
        else:
            uploaded_name = args.image

    apply_convenience_overrides(wf, args, uploaded_name)

    for item in args.set or []:
        if "=" not in item or "." not in item.split("=", 1)[0]:
            raise ValueError(f"Invalid --set format '{item}', expected node_id.field=value")
        lhs, rhs = item.split("=", 1)
        nid, field = lhs.split(".", 1)
        if nid not in wf:
            raise KeyError(f"Node ID '{nid}' not found in workflow")
        wf[nid].setdefault("inputs", {})[field] = parse_value(rhs)

    client_id = uuid.uuid4().hex
    resp = http_json(f"{base}/prompt", method="POST", payload={"prompt": wf, "client_id": client_id})
    prompt_id = resp["prompt_id"]

    deadline = time.time() + args.timeout
    history_entry = None
    while time.time() < deadline:
        hist = http_json(f"{base}/history/{prompt_id}")
        if prompt_id in hist:
            history_entry = hist[prompt_id]
            break
        time.sleep(1.0)

    if history_entry is None:
        raise TimeoutError(f"Timed out waiting for prompt_id={prompt_id} after {args.timeout}s")

    status = history_entry.get("status", {})
    if status.get("status_str") == "error":
        raise RuntimeError(f"ComfyUI execution error: {json.dumps(status, ensure_ascii=False)}")

    outputs = []
    out_dir = Path(args.out_dir) if args.out_dir else None
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    for nid, node_out in history_entry.get("outputs", {}).items():
        for img in node_out.get("images", []):
            filename = img.get("filename")
            subfolder = img.get("subfolder", "")
            img_type = img.get("type", "output")
            rec = {"node_id": nid, "filename": filename, "subfolder": subfolder, "type": img_type}
            if out_dir and filename:
                qs = urllib.parse.urlencode({"filename": filename, "subfolder": subfolder, "type": img_type})
                dest = out_dir / filename
                with urllib.request.urlopen(f"{base}/view?{qs}", timeout=60) as r:
                    dest.write_bytes(r.read())
                rec["saved_to"] = str(dest)
            outputs.append(rec)

    print(json.dumps({"prompt_id": prompt_id, "status": status.get("status_str", "success"), "outputs": outputs}, ensure_ascii=False, indent=2))


def _extract_prompt_texts(api_wf: dict) -> list[dict]:
    texts = []
    if not isinstance(api_wf, dict):
        return texts
    for nid, node in api_wf.items():
        if not isinstance(node, dict):
            continue
        ctype = node.get("class_type", "")
        inputs = node.get("inputs", {})
        if "CLIPTextEncode" in ctype or "PrimitiveString" in ctype:
            val = inputs.get("text") if "text" in inputs else inputs.get("value")
            if isinstance(val, str) and val.strip():
                texts.append({
                    "node_id": nid,
                    "class_type": ctype,
                    "title": node.get("_meta", {}).get("title", ""),
                    "text": val,
                })
    return texts


def _extract_outputs(entry: dict) -> list[dict]:
    outs = []
    for nid, node_out in entry.get("outputs", {}).items():
        for img in node_out.get("images", []):
            outs.append({
                "node_id": nid,
                "filename": img.get("filename"),
                "subfolder": img.get("subfolder", ""),
                "type": img.get("type", "output"),
            })
    return outs


def cmd_history(args):
    base = args.url.rstrip("/")
    if args.id:
        hist = http_json(f"{base}/history/{urllib.parse.quote(args.id)}")
    else:
        hist = http_json(f"{base}/history?max_items={args.limit}")
    items = []
    for pid, entry in hist.items():
        prompt_tuple = entry.get("prompt", [])
        number = prompt_tuple[0] if len(prompt_tuple) > 0 else 0
        api_wf = prompt_tuple[2] if len(prompt_tuple) > 2 and isinstance(prompt_tuple[2], dict) else {}
        status = entry.get("status", {}).get("status_str", "unknown")
        items.append({
            "number": number,
            "prompt_id": pid,
            "status": status,
            "prompts": _extract_prompt_texts(api_wf),
            "outputs": _extract_outputs(entry),
        })
    items.sort(key=lambda x: x["number"], reverse=True)
    print(json.dumps({"count": len(items), "history": items[: args.limit]}, ensure_ascii=False, indent=2))


def cmd_save_last(args):
    base = args.url.rstrip("/")
    if args.id:
        hist = http_json(f"{base}/history/{urllib.parse.quote(args.id)}")
        if args.id not in hist:
            raise KeyError(f"prompt_id '{args.id}' not found in ComfyUI history")
        pid, entry = args.id, hist[args.id]
    else:
        hist = http_json(f"{base}/history?max_items=10")
        if not hist:
            raise RuntimeError("ComfyUI history is empty; run a workflow in ComfyUI first.")
        pid, entry = max(
            hist.items(),
            key=lambda kv: kv[1].get("prompt", [0])[0] if isinstance(kv[1].get("prompt"), list) and kv[1]["prompt"] else 0,
        )

    prompt_tuple = entry.get("prompt", [])
    if len(prompt_tuple) < 3 or not isinstance(prompt_tuple[2], dict):
        raise RuntimeError(f"No API workflow found in history entry {pid}")
    api_wf = prompt_tuple[2]

    out_path = Path(args.name)
    if not out_path.is_absolute() and out_path.parent == Path("."):
        WORKFLOWS_DIR.mkdir(parents=True, exist_ok=True)
        fname = args.name if args.name.endswith(".json") else f"{args.name}.json"
        out_path = WORKFLOWS_DIR / fname
    else:
        out_path.parent.mkdir(parents=True, exist_ok=True)

    out_path.write_text(json.dumps(api_wf, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"prompt_id": pid, "saved_to": str(out_path), "nodes": len(api_wf)}, ensure_ascii=False, indent=2))


def _read_png_text_chunks(png_path: Path) -> dict[str, str]:
    data = png_path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Not a valid PNG file: {png_path}")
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


def cmd_extract_png(args):
    png_path = Path(args.png)
    if not png_path.is_file():
        raise FileNotFoundError(f"PNG not found: {png_path}")
    chunks = _read_png_text_chunks(png_path)
    api_wf = json.loads(chunks["prompt"]) if "prompt" in chunks else {}
    prompts = _extract_prompt_texts(api_wf)

    if args.save_workflow:
        out_wf = Path(args.save_workflow)
        if not out_wf.is_absolute() and out_wf.parent == Path("."):
            WORKFLOWS_DIR.mkdir(parents=True, exist_ok=True)
            fname = args.save_workflow if args.save_workflow.endswith(".json") else f"{args.save_workflow}.json"
            out_wf = WORKFLOWS_DIR / fname
        else:
            out_wf.parent.mkdir(parents=True, exist_ok=True)
        out_wf.write_text(json.dumps(api_wf, ensure_ascii=False, indent=2), encoding="utf-8")

    loras = []
    seeds = []
    for nid, node in (api_wf.items() if isinstance(api_wf, dict) else []):
        if not isinstance(node, dict):
            continue
        inputs = node.get("inputs", {})
        ctype = node.get("class_type", "")
        if "Lora" in ctype:
            for k, v in inputs.items():
                if isinstance(v, dict) and v.get("on") and v.get("lora"):
                    loras.append({"lora": v.get("lora"), "strength": v.get("strength")})
                elif k == "lora_name" and isinstance(v, str):
                    loras.append({"lora": v, "strength": inputs.get("strength_model")})
        for sk in ("seed", "noise_seed"):
            if sk in inputs and isinstance(inputs[sk], int):
                seeds.append({"node_id": nid, "class_type": ctype, sk: inputs[sk]})

    print(
        json.dumps(
            {
                "file": str(png_path),
                "has_prompt_metadata": bool(api_wf),
                "prompts": prompts,
                "loras": loras,
                "seeds": seeds,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def main():
    parser = argparse.ArgumentParser(description="ComfyUI lightweight CLI")
    parser.add_argument("--url", default=DEFAULT_URL, help=f"ComfyUI base URL (default: {DEFAULT_URL})")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Check ComfyUI system stats and queue")

    p_models = sub.add_parser("models", help="List available models")
    p_models.add_argument("--type", default="checkpoints", help="Model folder (checkpoints, diffusion_models, loras, upscale_models, vae)")
    p_models.add_argument("--filter", default="", help="Case-insensitive substring filter")

    sub.add_parser("list", help="List workflow templates in skill workflows/ directory")

    p_inspect = sub.add_parser("inspect", help="Inspect editable nodes of an API-format workflow")
    p_inspect.add_argument("workflow", help="Workflow name or path")
    p_inspect.add_argument("--all", action="store_true", help="Show all nodes, not just common editable ones")

    p_upload = sub.add_parser("upload", help="Upload a local image to ComfyUI input/")
    p_upload.add_argument("image", help="Local image path")
    p_upload.add_argument("--subfolder", default="", help="Optional input subfolder")

    p_run = sub.add_parser("run", help="Run an API-format workflow")
    p_run.add_argument("workflow", help="Workflow name or path")
    p_run.add_argument("--prompt", default=None, help="Positive prompt override")
    p_run.add_argument("--negative", default=None, help="Negative prompt override")
    p_run.add_argument("--image", default=None, help="Local image path or uploaded filename for LoadImage")
    p_run.add_argument("--seed", type=int, default=None, help="Seed (-1 for random)")
    p_run.add_argument("--width", type=int, default=None, help="Latent width")
    p_run.add_argument("--height", type=int, default=None, help="Latent height")
    p_run.add_argument("--set", action="append", help="Override node input: node_id.field=value")
    p_run.add_argument("--out-dir", default=None, help="Download output images to this directory")
    p_run.add_argument("--timeout", type=int, default=300, help="Wait timeout in seconds")

    p_hist = sub.add_parser("history", help="Show recent ComfyUI runs, prompts, and output images")
    p_hist.add_argument("--limit", type=int, default=5, help="Max history items to show")
    p_hist.add_argument("--id", default=None, help="Specific prompt_id to inspect")

    p_save_last = sub.add_parser("save-last", help="Save the latest (or specified) run's API workflow as a template")
    p_save_last.add_argument("name", help="Template name (saved under workflows/) or output JSON path")
    p_save_last.add_argument("--id", default=None, help="Specific prompt_id to save")

    p_extract = sub.add_parser("extract-png", help="Extract prompt, LoRAs, seeds, and API workflow from a ComfyUI PNG")
    p_extract.add_argument("png", help="Path to a ComfyUI-generated PNG file")
    p_extract.add_argument("--save-workflow", default=None, help="Optionally save extracted API workflow JSON")

    args = parser.parse_args()
    try:
        if args.command == "status":
            cmd_status(args)
        elif args.command == "models":
            cmd_models(args)
        elif args.command == "list":
            cmd_list(args)
        elif args.command == "inspect":
            cmd_inspect(args)
        elif args.command == "upload":
            cmd_upload(args)
        elif args.command == "run":
            cmd_run(args)
        elif args.command == "history":
            cmd_history(args)
        elif args.command == "save-last":
            cmd_save_last(args)
        elif args.command == "extract-png":
            cmd_extract_png(args)
    except urllib.error.URLError as e:
        print(json.dumps({"error": f"Cannot connect to ComfyUI at {args.url}: {e}"}), file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
