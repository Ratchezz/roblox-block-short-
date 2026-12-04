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
   - `action` / `set` / `camera` come only from `config/scene_kit.json`; `serious_stare` is reserved
     for the outro, which `finalize()` appends; do not write the outro scene yourself.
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

- `blender/build_host.py` builds `blender/host.blend` (git-ignored) entirely by script: the host
  (colors from `host` in `channel.json`), a rigid toy rig with the 16 actions named in
  `scene_kit.json`, the 4 sets and the 4 vertical cameras. `s03_visuals` rebuilds it by itself when
  `build_host.py`, `rig_util.py`, `channel.json` or `scene_kit.json` is newer than the .blend.
  Manual build: `blender -b --factory-startup --python-exit-code 1 -P blender/build_host.py`.
- `blender/render_scenes.py -- <clip> [--draft] [--scenes 1,2] [--stills]` renders one Blender
  process per clip into `bg/frames_XX/`; `s03_visuals` encodes each to `bg/scene_XX.mp4` (x264
  crf 18) and deletes the PNGs. `--stills` writes one `bg/still_XX.png` per scene: use it to check
  framing before a long render.
- Speed (EEVEE, T1000): ~0.8 s/frame at 1080×1920 (≈ 20 min for a 50 s clip), ~0.22 s/frame with
  `--draft`. Run full renders in the background.
- Layout contract with the captions: every camera frames the face inside 0.28–0.58 of the frame
  height. The big number sits at `big_number_y_with_host` (0.17), captions at `captions.y` (0.64).
  If you touch `CAMS` in `build_host.py`, re-check with `--stills`.
- New action: add it to `scene_kit.json` and to `actions_spec()` in `build_host.py` with the same
  name. Loops must end on their first pose; poses hold, motions play once.
- The current host is our own procedural design. The user has decided to move to a real R15 model:
  MrXen0's "Roblox Blocky R15 RIG" v1.2 in `assets/rig/` (local only, see its README for the
  license). Open it with `--disable-autoexec`. Never commit it or any .blend built from it (the
  repo is public), and never use someone else's avatar, Toolbox models or Mixamo assets.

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
