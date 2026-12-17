---
name: comfyui
description: >-
  General-purpose guide and lightweight CLI to inspect, manage, and operate the
  user's local ComfyUI instance via its HTTP API. Use this skill whenever the user
  asks to check ComfyUI status, find installed models or LoRAs, inspect or run
  workflows, generate or upscale images, or automate ComfyUI tasks.
---

# ComfyUI Local Control Skill

Operate the user's local ComfyUI installation via [comfy_cli.py](./scripts/comfy_cli.py) with minimal token and context overhead.

## Local Environment & Directory Map

- **ComfyUI Root**: `$env:COMFYUI_ROOT`
- **Python Executable**: `python`
- **Default API Endpoint**: `http://127.0.0.1:8188` (override with `--url` or `COMFYUI_URL`)
- **Models Directory**: `$env:COMFYUI_ROOT\models\`
  - Checkpoints: `models\checkpoints`
  - Diffusion / UNET models: `models\diffusion_models`, `models\unet`
  - LoRAs: `models\loras`
  - VAEs: `models\vae`
  - Text encoders / CLIP: `models\text_encoders`, `models\clip`
  - Upscalers: `models\upscale_models`, `models\latent_upscale_models`
  - ControlNet: `models\controlnet`
- **Saved UI Workflows**: `$env:COMFYUI_ROOT\user\default\workflows\`
- **Input / Output**: `ComfyUI\input\` and `ComfyUI\output\`
- **Skill API Templates**: `./workflows/` (or any API-format `.json` path passed directly to `run`)

> Resolve relative paths from this skill directory. Respect tool approvals. COMFYUI_ROOT defaults to ~/ComfyUI.

---

## Standard Operating Procedure (SOP)

### Step 1: Connect & Verify ComfyUI
Check that the server is reachable, inspect GPU/VRAM, and check queue load:
```powershell
python "./scripts/comfy_cli.py" status
```
If connection fails, check whether `python.exe` (`main.py`) is running and which port it listens on via `Get-NetTCPConnection`.

### Step 2: Discover Models, LoRAs, and Upscalers
Query live model lists via API (or list files under `ComfyUI\models\<type>`):
```powershell
python "./scripts/comfy_cli.py" models --type loras
```
Common `--type` values: `checkpoints`, `diffusion_models`, `loras`, `vae`, `upscale_models`, `latent_upscale_models`, `controlnet`, `text_encoders`. Use `--filter <keyword>` to narrow results.

### Step 3: Locate & Inspect Workflows
List workflows across both the skill's `workflows/` folder and `ComfyUI\user\default\workflows\`, showing `API` vs `UI` format:
```powershell
python "./scripts/comfy_cli.py" list
```
- **API Format (`API`)**: Ready to run. Inspect only editable nodes instead of reading the whole JSON:
  ```powershell
  python "./scripts/comfy_cli.py" inspect "<workflow_path_or_name>"
  ```
- **UI Format (`UI`)**: ComfyUI's `/prompt` endpoint only accepts **API Format**. If the target workflow is `UI` only, ask the user to export it in ComfyUI (`Settings -> Enable Dev mode Options -> Save (API Format)`), or export it via browser if requested.

### Step 4: Upload Input Images (If Needed)
`run --image "C:\path\to\img.png"` uploads local files automatically to `ComfyUI\input\` and sets the first `LoadImage` node. To upload separately:
```powershell
python "./scripts/comfy_cli.py" upload "C:\path\to\img.png"
```

### Step 5: Execute & Retrieve Outputs
Run any API-format workflow with convenience flags and/or exact `--set node_id.field=value` overrides:
```powershell
python "./scripts/comfy_cli.py" run "<workflow_path_or_name>" --prompt "..." --seed -1 --set 10.steps=8
```
- Use `--out-dir "<dir>"` to download outputs to a specific folder; otherwise files remain in `$env:COMFYUI_ROOT\output\<subfolder>\<filename>`.
- Report the exact output file path(s) and `prompt_id` to the user.

### Step 6: Inspect History, Grab Web-Run Workflows, or Extract PNG Metadata
- **View recent runs (prompts + outputs)** from ComfyUI web UI or API:
  ```powershell
  python "./scripts/comfy_cli.py" history --limit 5
  ```
- **Save the latest web-run workflow as a reusable API template** (no Dev Mode export needed):
  ```powershell
  python "./scripts/comfy_cli.py" save-last "<template_name>"
  ```
- **Extract prompt, LoRAs, seeds, and API workflow from any generated PNG**:
  ```powershell
  python "./scripts/comfy_cli.py" extract-png "image.png"
  ```
