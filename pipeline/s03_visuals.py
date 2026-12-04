"""Stage 3 — timings.json → bg/scene_XX.mp4 (one clip per scene, exact frame counts)

render.use_3d = true  → Blender renders the host in its set, per scene (blender/render_scenes.py).
                        render.host = "r15" (default) uses the local R15 rig (render.r15_rig, never
                        committed); without that file it falls back to the procedural blocky host.
                        blender/host_<kind>.blend is rebuilt by blender/build_host.py whenever the
                        build scripts, the config or the rig file change.
render.use_3d = false → animated two-color gradient per scene (ffmpeg only, fast fallback)
Blender also writes bg/sfx_XX.json for the audio mix.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from .common import CONFIG_DIR, ROOT, StageError, load_json, log, run

DEFAULT_BLENDER = r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"
BLENDER_DIR = ROOT / "blender"
DEFAULT_R15_RIG = "assets/rig/MrXen0_R15RIG_v1.2.blend"


def scene_frames(timings: dict, fps: int) -> list[int]:
    frames = []
    for sc in timings["scenes"]:
        frames.append(max(1, round(sc["end"] * fps) - round(sc["start"] * fps)))
    return frames


# ------------------------------------------------------------------ fallback: gradients
def gradient_clip(out: Path, frames: int, colors: tuple[str, str], cfg: dict, draft: bool) -> None:
    w, h, fps = cfg["video"]["width"], cfg["video"]["height"], cfg["video"]["fps"]
    if draft:
        w, h = w // 2, h // 2
    c0, c1 = (c.lstrip("#") for c in colors)
    src = (
        f"gradients=s={w}x{h}:r={fps}:c0=0x{c0}:c1=0x{c1}:"
        f"x0=0:y0=0:x1={w}:y1={h}:speed=0.012:type=linear"
    )
    run([
        "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", src,
        "-frames:v", frames, "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", out,
    ])


# ------------------------------------------------------------------ Phase 2: Blender host
def blender_exe() -> Path:
    path = os.environ.get("BLENDER_PATH") or DEFAULT_BLENDER
    if Path(path).is_file():
        return Path(path)
    found = shutil.which("blender")
    if found:
        return Path(found)
    raise StageError(
        f"ไม่พบ Blender ที่ {path} — ใส่ BLENDER_PATH ใน .env หรือปิด render.use_3d ใน config/channel.json"
    )


def host_kind(cfg: dict) -> tuple[str, Path | None]:
    """"r15" when asked for and the rig file is here, otherwise the procedural host."""
    if cfg["render"].get("host", "r15") == "r15":
        rig = ROOT / cfg["render"].get("r15_rig", DEFAULT_R15_RIG)
        if rig.is_file():
            return "r15", rig
        log(f"  ⚠ ไม่พบริก R15 ที่ {rig} — ใช้พิธีกรบล็อกแบบ procedural แทน (ดู assets/rig/README.md)")
    return "procedural", None


def ensure_host(blender: Path, cfg: dict) -> Path:
    kind, rig = host_kind(cfg)
    blend = BLENDER_DIR / f"host_{kind}.blend"
    sources = [BLENDER_DIR / "build_host.py", BLENDER_DIR / "rig_util.py",
               CONFIG_DIR / "channel.json", CONFIG_DIR / "scene_kit.json"] + ([rig] if rig else [])
    if blend.exists() and blend.stat().st_mtime >= max(s.stat().st_mtime for s in sources):
        return blend
    log(f"  สร้างตัวละคร ({kind}) + ฉาก (blender/{blend.name}) ...")
    # --disable-autoexec: the third-party rig file carries its own Python, which must never run
    run([blender, "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
         "-P", BLENDER_DIR / "build_host.py", "--", "--host", kind])
    if not blend.exists():
        raise StageError(f"build_host.py ไม่ได้สร้าง blender/{blend.name}")
    return blend


def run_blender(cmd: list) -> None:
    """Run Blender, showing only its per-scene progress lines."""
    proc = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    tail: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        tail = (tail + [line])[-80:]
        if line.startswith("[3d]"):
            log("  " + line.rstrip()[5:])
    if proc.wait() != 0:
        raise StageError("Blender render ล้มเหลว:\n" + "".join(tail)[-3000:])


def encode_frames(frames_dir: Path, out: Path, n: int, cfg: dict, draft: bool) -> None:
    w, h, fps = cfg["video"]["width"], cfg["video"]["height"], cfg["video"]["fps"]
    if draft:
        w, h = w // 2, h // 2
    got = len(list(frames_dir.glob("f_*.png")))
    if got != n:
        raise StageError(f"{frames_dir.name}: ได้ {got} เฟรม แต่ต้องมี {n}")
    run([
        "ffmpeg", "-y", "-v", "error", "-framerate", fps, "-start_number", 1, "-i", frames_dir / "f_%04d.png",
        "-frames:v", n, "-vf", f"scale={w}:{h}:flags=lanczos,format=yuv420p", "-r", fps,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", out,
    ])
    shutil.rmtree(frames_dir)


def render_3d(clip_dir: Path, timings: dict, cfg: dict, draft: bool) -> None:
    blender = blender_exe()
    blend = ensure_host(blender, cfg)
    cmd = [blender, "-b", "--disable-autoexec", blend, "--python-exit-code", "1",
           "-P", BLENDER_DIR / "render_scenes.py", "--", clip_dir]
    if draft:
        cmd.append("--draft")
    log(f"  เรนเดอร์ 3D {len(timings['scenes'])} ฉาก (Blender, อาจใช้เวลาหลายนาที)")
    run_blender(cmd)
    fps = cfg["video"]["fps"]
    for sc, n in zip(timings["scenes"], scene_frames(timings, fps)):
        sid = int(sc["id"])
        encode_frames(clip_dir / "bg" / f"frames_{sid:02d}", clip_dir / "bg" / f"scene_{sid:02d}.mp4", n, cfg, draft)


def run_stage(clip_dir: Path, cfg: dict, draft: bool = False) -> None:
    timings = load_json(clip_dir / "timings.json")
    fps = cfg["video"]["fps"]
    bg = clip_dir / "bg"
    bg.mkdir(exist_ok=True)
    for old in bg.glob("scene_*.mp4"):
        old.unlink()
    for old in bg.glob("sfx_*.json"):
        old.unlink()

    if cfg["render"].get("use_3d"):
        render_3d(clip_dir, timings, cfg, draft)
        log(f"  ฉาก 3D {len(timings['scenes'])} ฉาก")
        return

    palette = cfg["render"]["palette"]
    for i, (sc, frames) in enumerate(zip(timings["scenes"], scene_frames(timings, fps))):
        gradient_clip(bg / f"scene_{sc['id']:02d}.mp4", frames, tuple(palette[i % len(palette)]), cfg, draft)
    log(f"  พื้นหลัง {len(timings['scenes'])} ฉาก")
