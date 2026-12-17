---
name: krea2-image-prompt-generator
description: Generate, iterate, and archive structured 10-point natural language AI image prompts for Krea 2 (and similar Qwen3-VL / modern diffusion models). Use whenever the user asks to analyze a reference image's art style, adapt a character (with LoRA or portrait), write/revise 10-point prompts, or archive/reuse favorite styles, characters, and camera presets.
---

# Krea 2 Image Prompt Generator

Generate detailed, natural-language image generation prompts following the user's structured 10-section template, specifically tailored for Krea 2 (Qwen3-VL text encoder) and ComfyUI workflows.

## Core Modes

### 1. Style Extraction from Reference Image
When the user provides a reference image to analyze its style:
- Focus on extracting **6. Art Style & Medium**, **7. Color Palette**, **9. Lighting & Texture**, and **10. Graphic Design & Typography** (plus **Overall impression**).
- Keep descriptions concrete and transferable (brushwork, line weight, shading, color harmony, lighting direction, material feel) so the style can be reused with any new character.

### 2. Character & LoRA Integration
- **With LoRA**: If the user mentions a LoRA or character name, check available LoRAs via the `comfyui` skill (`models --type loras --filter ...`) when needed, and place the exact trigger words cleanly into **1. Subject** (or **Overall impression** as required by the LoRA).
- **With Portrait + Character Name (No LoRA)**: Inspect the portrait carefully and translate hair color/length/bangs, eye color, distinctive accessories, outfit silhouette, and signature details into **1. Subject** and **Constraints** (must-keep features).

### 3. Incremental Iteration (Refining Generated Images)
When the user brings back a generated image with specific change requests (pose, outfit, camera angle, background, lighting, artifacts):
- **Preserve untouched sections** of the previous prompt as closely as possible so the approved style, character identity, and composition do not drift.
- **Only rewrite the sections affected** by the user's feedback (e.g., `2. Pose & Action`, `5. Camera & Perspective`, `8. Environment & Background`, or `Constraints`).
- Briefly summarize what changed so the user can verify before running.

### 4. Modular Archiving & Reuse (`./references/`)
To prevent forgetting effective prompts, store reusable building blocks in `./references/`:
- [styles.md](./references/styles.md) — Saved art style presets (Sections 6, 7, 9, 10).
- [characters.md](./references/characters.md) — Saved character descriptions, LoRA filenames, trigger words, and recommended weights (Section 1).
- [cameras.md](./references/cameras.md) — Proven composition & camera angle presets (Sections 4, 5).
- [favorites.md](./references/favorites.md) — Full archived winning prompts (date, image/seed, LoRAs, full prompt).

**Archiving workflow**:
- When the user shares a satisfying result (or asks to archive a run), extract its prompt/LoRAs/seed (using `comfyui` skill's `extract-png` or `history` if it came from ComfyUI) and append the reusable Style / Character / Camera modules or full entry to the corresponding file in `./references/`.
- When the user asks to reuse an archived style, character, or camera, read only the relevant `./references/*.md` file and assemble the 10-point prompt.
- **Refresh the visual Prompt Gallery (`$env:KREA_GALLERY\index.html`)** whenever new images are added to `$env:KREA_GALLERY` or the user asks to update/view their gallery:
  ```powershell
  python "./scripts/build_gallery.py" "$env:KREA_GALLERY"
  ```

## Prompt Writing & Conflict Check Rules

- **Front-Loading & K2 Length Budget (K2-Specific)**: Place the highest-priority framing, camera angle, and core pose/gaze cues directly in the opening `Create a ...` sentence where text-encoder attention is strongest. Keep prompts compact to prevent K2 (Qwen3-VL) attention dilution: when a draft grows long, condense each section into 1–2 high-signal sentences—**while strictly preserving all 10 numbered sections (`1.`–`10.`), `Overall impression`, and `Constraints` (never merge or drop template sections when compressing)**.
- **Positive Geometry Over Negatives**: Prefer direct positive spatial/geometric descriptions over negative constraints, and never use negative phrases containing the unwanted visual word itself (e.g., avoid `without crossing` or `not receding`, which activate `crossing`/`receding`). Describe the exact desired geometry instead (e.g., `straight vertical legs pressed neatly together`, `horizontal railing running left-to-right`).
- **Prior Decoupling (Breaking Model Habits)**: When a scene/angle combination triggers unwanted training priors (e.g., `three-quarter angle + road/platform` triggering walking + looking back; `knees relaxed` triggering a bent back leg/lifted heel; `corridor + railing` triggering a balcony or tunnel), decouple the triggers: lock body orientation (`facing straight forward`) separately from head turn (`head turned 60° right`), use static rigid descriptors instead of motion/relaxed verbs, and anchor spatial layout with concrete structural elements (solid doorknob door, ceiling overhang, horizontal railing).
- **Straight-On Alignment & Grip Specificity**: When switching to a straight-on front-facing shot, strip all residual `tilt`, degree-turn (`30 degrees`), and off-center cues (`slightly right of center`) across every section—leftover `tilt` cues stack into a Dutch-tilt camera angle; explicitly specify `straight-on eye-level view`, `level horizon`, `level shoulders`, and `centered in the frame`. For held props (e.g. a bouquet), use explicit grip geometry (`hands wrapped together around the stems`) rather than open-palm verbs like `offering` or `cradling`.
- **Body-Mark Anchoring**: Never leave `scar` or body-mark tags unanchored (e.g. `star-shaped scar` alone causes K2 to draw facial scratches/blood streaks). Always anchor the exact location (`small star-shaped mark on her chest`), prefer `mark` over `scar` for non-wound emblems, and add `clean, smooth, unblemished facial skin` when the face must stay clear.
- **Visualizing Abstract Moods & Atmosphere**: Translate abstract emotions or moods into concrete visual symptoms (e.g., "shy" → upturned inner eyebrows, watery eyes, deep blush across cheeks and ear tips, hunched shoulders; "atmospheric" → volumetric light beam, foreground bokeh particles, distant bokeh lights, cool-warm light contrast).
- **User-Intent Fidelity Check**: Before outputting or running a prompt, verify line-by-line against every explicit requirement from the user (pose, foot placement, gaze, outfit, framing). Do not silently alter or drop a user-specified detail when simplifying; if a constraint conflicts or needs a trade-off, flag it and ask first.
- **Conflict Detection & Prompt/Seed/LoRA Synergy**: Before finalizing or running, check for contradictions between the user's new request, archived style/character presets, and `Constraints` (time-of-day, lighting, art style, gaze/outfit) and **explicitly ask the user how to resolve any conflict**. When iterating in ComfyUI, remind the user to randomize Seed when changing major poses/angles, and suggest lowering character LoRA strength (`0.35–0.45`) when strong outfit changes or expressive emotions clash with the LoRA's default persona.

## Output Template

Always structure the generated prompt using the exact template below, filling every bracketed placeholder with vivid, concrete English natural-language descriptions (while keeping any requested exact text strings, character names, or custom typography intact):

```text
Create a [图片类型] featuring [主体].

1. Subject:
[人物身份、数量、外貌、服装、辨识特征]

2. Pose & Action:
[人物动作、姿势、身体方向、手部动作]

3. Expression & Emotion:
[面部表情、眼神、人物气质]

4. Composition:
[景别、构图方式、主体位置、画面占比]

5. Camera & Perspective:
[镜头角度、视角、景深、透视关系]

6. Art Style & Medium:
[绘画风格、艺术流派、媒介、渲染方式]

7. Color Palette:
[主色、辅助色、点缀色、色彩氛围]

8. Environment & Background:
[环境、背景元素、空间层次]

9. Lighting & Texture:
[光源方向、光影效果、材质、纹理]

10. Graphic Design & Typography:
[排版、文字、装饰元素、视觉层级]

Overall impression:
[希望最终呈现的整体感觉]

Constraints:
[必须保留的元素、禁止出现的元素、画幅比例、人物数量、其他限制]
```
