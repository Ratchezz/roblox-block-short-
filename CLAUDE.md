# รู้ไหมใครถาม — guide for Claude

Thai YouTube Shorts channel: absurd questions ("ต้องตดคนละกี่ครั้ง ถึงจะแทนอากาศทั้งโลก?") answered
seriously with **real, sourced numbers**. A blocky Roblox-style host (our own design, rendered in
Blender) presents. 30–60 s, 1080×1920, Thai voice + Thai captions. Talk to the user in Thai.

Pipeline: `python run.py` runs script → voice → visuals → captions → assemble, skipping stages whose
output is newer than their inputs. Exit code 3 = waiting for a human, 1 = error.

## Making a clip (when the user says "ทำคลิป: <question>")

1. **Pick the angle.** The question must be absurd but answerable with arithmetic on real data.
   Run `python -m pipeline.titles` and do not use a blocked title formula.
2. **Research with WebSearch.** Every number on screen needs a primary or reputable source
   (papers, NASA, UN, government health sites). Do the math yourself and write the working into
   that source's `note` ("คำนวณเอง: …"). If a number can't be sourced, change the script, never guess.
3. **Write the script.** Create `output/<YYYY-MM-DD>_<english-slug>/script.json`, following the
   schema in `pipeline/s01_script.py` (`script_schema`) and the Thai rules in `rules_text`.
   Example: `examples/fart-replace-air/script.json`. Key rules:
   - 5–9 scenes, one or two short spoken sentences each, about 40–55 s in total (14 Thai chars/s).
   - `narration` has **no digits**: write numbers as Thai words; put the figure in `big_number`.
   - Every scene with `big_number` lists `source_ids`.
   - `narration_en` is the English subtitle line shown under the Thai captions. Translate naturally
     and keep it short (≤ ~110 chars). Put `,` `.` `?` or `:` exactly where the Thai narration has
     a space, so the English has as many clauses as the Thai has phrases: each clause then
     appears while its Thai phrase is spoken. Digits are fine here (it isn't voiced).
   - Choose `action`, `set`, `camera`, `fx` and `props` from `config/scene_kit.json` to show what
     the narration describes (rule 16). Use empty arrays for unused `fx` and `props`.
     `finalize()` appends the outro with the reserved `serious_stare` action.
   - `hook_text` is at most ~20 chars and is shown big for the first 3 s.
4. **Lint, then run:** `python -m pipeline.lint <script.json>`, then `python run.py --clip <folder>`.
   It stops at the voice stage (exit 3) and writes `voice_script.txt`.
5. **Voice (Magnific, in the built-in browser).** Tell the user that the voice is next and wait for
   them to log in (never type credentials).
   - Open `https://www.magnific.com/app/voiceover-generator`. Model **ElevenLabs v4**; Speaker 1 =
     **naomi** under My voices (press the reactivate icon if it says Inactive).
   - Paste `voice_script.txt` exactly (one line per scene) and press Generate (~120 credits per 50 s).
   - The pane is narrow: set the viewport to 1440×1000 to see the Creations feed and its Download button.
   - **Ask the user before downloading** (file name, source, size). The file lands in
     `%USERPROFILE%\Downloads\magnific_*.mp3`; move it to `<clip>/voice.mp3`.
6. **Finish:** `python run.py --clip <folder>`. Check the log: Whisper match should be ≥ 0.8
   (`timings.json` → `matched`). Spot-check the scene cuts against pauses
   (`ffmpeg -i voice.mp3 -af silencedetect=noise=-35dB:d=0.25 -f null -`).
7. **Review before reporting.** Make a contact sheet of `final.mp4` and look at it: captions
   legible and not covering the host's face, numbers match the narration, no blank frames.
   Never upload or publish without the user's explicit OK.

## Visuals (Blender)

`render.use_3d` in `config/channel.json` switches between the Blender host (true) and plain
gradients (false, fast, for testing). Blender is found via `BLENDER_PATH` in `.env`, else
`C:\Program Files\Blender Foundation\Blender 5.3\blender.exe`.

- Host: `render.host` = `"r15"` (default) or `"procedural"`.
  - `r15`: the 15 body meshes of MrXen0's "Roblox Blocky R15 RIG" v1.2 (`render.r15_rig`, default
    `assets/rig/MrXen0_R15RIG_v1.2.blend`, local only, see `assets/rig/README.md`). `build_host.py`
    appends only those meshes, bakes their rest pose turned to face -Y and scaled 1.76/4.5 (head
    centre at 1.76 m), recolors them with `host` colors from `channel.json` (shirt sleeves, skin
    forearms/hands/head, pants, cap-colored shoes) and puts them on our own FK skeleton. Our face
    (eyes, brows, lip-sync mouth) hugs the head cylinder; the "?" cap is a dome + brim. The rig's
    controls, drivers, widgets, texture (it paints a Roblox face) and its UI script are purged and
    asserted absent. The inner parts at elbow/knee/hip are inset a few mm to stop z-fighting.
  - `procedural`: our original box-built host. Used automatically, with a warning, when the rig
    file is missing, so a fresh clone still renders.
  - Both share bone names (`hips chest head upper_arm/forearm/hand thigh/shin/foot .L/.R`, eyes,
    brows, `mouth_ctrl`), so the actions, NLA layering and root motion use the same code.
    Body-specific numbers (joint heights, chin/face targets, how far `point_at_camera` crosses)
    live in the profile `P` at the top of the character section of `build_host.py`.
- `blender/build_host.py` builds `blender/host_<kind>.blend` (git-ignored) with the host, the
  actions, sets and vertical cameras named in `scene_kit.json`. `s03_visuals` picks the
  kind and rebuilds it when `build_host.py`, `rig_util.py`, `channel.json`, `scene_kit.json` or the
  rig file is newer. Manual build:
  `blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P blender/build_host.py -- --host r15`.
- `blender -b --disable-autoexec blender/host_r15.blend -P blender/render_scenes.py -- <clip> [--draft] [--scenes 1,2] [--stills]`
  renders one Blender process per clip into `bg/frames_XX/`; `s03_visuals` encodes each to
  `bg/scene_XX.mp4` (x264 crf 18) and deletes the PNGs. `--stills` writes one `bg/still_XX.png` per
  scene: use it to check framing before a long render.
- Speed (EEVEE, T1000): ~0.8 s/frame at 1080×1920 (≈ 20 min for a 50 s clip), ~0.22 s/frame with
  `--draft`. Run full renders in the background.
- On close-up, medium, wide and three-quarter shots, frame the face within 0.28–0.58 of the frame
  height. Aerial shots, space and the final faint pose can use different framing. The big number
  sits at 0.17, Thai captions at 0.64, and English captions in the 0.66–0.77 band.
  The R15 head is smaller than the procedural one, so `CAM_DIST_SCALE` pulls close_up/medium in.
  If you touch `CAMS` or the profile in `build_host.py`, re-check with `--stills`.
- New action: add it to `scene_kit.json` and to `actions_spec()` in `build_host.py` with the same
  name. Loops must end on their first pose; poses hold, motions play once. Check it on both hosts:
  the R15 hands are big slabs and easily cover the face.
- R15 rig rules: always open it with `--disable-autoexec`; never run, copy or save its text block
  `MrXen0_R15RIGUI_v1.0.py`; don't install the Wiggle add-on it mentions. Never commit the rig or any
  .blend built from it (the repo is public; `assets/rig/*.blend` and `blender/*.blend` are ignored).
  Never use someone else's avatar, Toolbox models or Mixamo assets.

### Visual kit

Show the subject of each line in the shot, with at most two consecutive presenter-only scenes.
Use `space` for Earth and its atmosphere, `lab` for experiments, and `crowd_field` with `aerial`
for a crowd. `three_quarter` shows the face and the gas jet in the same full-body frame. Choose
`fx` such as `stink_lines` or `n2_molecules` and `props` such as `bean_can` or `gas_bag` when
they depict the narration. The fart actions spawn gas puffs automatically. Animation renders
write `bg/sfx_XX.json` with scene-relative sound events. The assembler aligns them to
`timings.json` and mixes the synthetic sounds from `assets/sfx/` before loudness normalization.

## Gotchas (already fixed, don't reintroduce)

- ffmpeg 9 removed `-vsync`; use `-fps_mode`.
- faster-whisper's own decoder breaks on new PyAV (`metadata_errors`); `align._load_16k` decodes with ffmpeg instead.
- edge-tts below 7.4 gets HTTP 403. Edge voice is for testing only; never publish it.
- One-pass loudnorm undershoots by 1–2 LU; `s05_assemble.loudnorm_filter` does two passes.
- Thai in the Windows console: call `utf8_console()` in any new CLI entry point.
- On this machine, multi-line PowerShell commands sometimes print nothing; use the Bash tool for gh/ffmpeg chains.

## Never

- Commit `.env`, `client_secret*.json`, or `output/`.
- Ask for or handle API keys in chat; the user fills `.env` themselves.
- Use someone else's Roblox avatar, logos, or game assets for the host or sets.
