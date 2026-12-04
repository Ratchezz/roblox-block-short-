"""Stage 5 — bg clips + captions.ass + voice (+ music/sfx) → final.mp4

Optional audio, picked up automatically when present:
  assets/music/*.mp3|wav   background music, looped and ducked under the voice
  assets/sfx/pop.mp3|wav   played when a big number pops in
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import zlib
from pathlib import Path

from .common import ASSETS_DIR, AUDIO_EXTS, StageError, ffprobe_duration, find_audio, load_json, log, run


def pick_music(seed: str) -> Path | None:
    tracks = sorted(p for p in (ASSETS_DIR / "music").glob("*") if p.suffix.lower() in AUDIO_EXTS)
    if not tracks:
        return None
    return tracks[zlib.crc32(seed.encode("utf-8")) % len(tracks)]


def loudnorm_filter(args: list, audio_graph: list[str], cur: str, total: float, clip_dir: Path, lufs: float) -> str:
    """Two-pass loudnorm. One pass undershoots short speech by 1–2 LU (−15.6 instead of −14)."""
    base = f"loudnorm=I={lufs}:TP=-1.5:LRA=11"
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", *map(str, args),
         "-filter_complex", ";".join([*audio_graph, f"[{cur}]{base}:print_format=json[m]"]),
         "-map", "[m]", "-t", f"{total:.3f}", "-f", "null", "-"],
        cwd=clip_dir, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    found = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", proc.stderr or "")
    if proc.returncode != 0 or not found:
        log("  (วัดความดังไม่สำเร็จ ใช้ loudnorm รอบเดียว)")
        return base
    m = json.loads(found.group(0))
    return (f"{base}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
            f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")


def run_stage(clip_dir: Path, cfg: dict) -> Path:
    script = load_json(clip_dir / "script.json")
    timings = load_json(clip_dir / "timings.json")
    W, H, fps = cfg["video"]["width"], cfg["video"]["height"], cfg["video"]["fps"]
    total = timings["video_duration"]

    fonts = clip_dir / "fonts"
    fonts.mkdir(exist_ok=True)
    font_file = Path(cfg["captions"]["font_file"])
    if not font_file.exists():
        raise StageError(f"ไม่พบฟอนต์ {font_file} — แก้ captions.font_file ใน config/channel.json")
    shutil.copy2(font_file, fonts / font_file.name)

    bg = [f"bg/scene_{s['id']:02d}.mp4" for s in timings["scenes"]]
    for rel in bg:
        if not (clip_dir / rel).exists():
            raise StageError(f"ไม่มี {rel} — รันขั้น visuals ก่อน")

    args: list = []
    for rel in bg:
        args += ["-i", rel]
    vi = len(bg)
    args += ["-i", timings["audio"]]
    next_in = vi + 1

    music = pick_music(script.get("slug", "")) if cfg["audio"].get("music_volume_db") is not None else None
    mi = None
    if music:
        args += ["-stream_loop", "-1", "-i", str(music)]
        mi, next_in = next_in, next_in + 1

    pops = [st["start"] + 0.1 for st, sc in zip(timings["scenes"], script["scenes"]) if sc.get("big_number")]
    sfx = find_audio(ASSETS_DIR / "sfx", "pop")
    si = None
    if sfx and pops:
        args += ["-i", str(sfx)]
        si = next_in

    video = (
        "".join(f"[{i}:v]" for i in range(len(bg)))
        + f"concat=n={len(bg)}:v=1:a=0,scale={W}:{H}:flags=lanczos,setsar=1,fps={fps},"
        + "subtitles=captions.ass:fontsdir=fonts[v]"
    )
    graph = [f"[{vi}:a]aresample=48000,apad=whole_dur={total}[voice]"]  # audio part only
    cur = "voice"
    if mi is not None:
        db = cfg["audio"]["music_volume_db"]
        graph += [
            f"[{mi}:a]aresample=48000,volume={db}dB[mus]",
            "[voice]asplit=2[vmain][vkey]",
            "[mus][vkey]sidechaincompress=threshold=0.02:ratio=6:attack=15:release=350[duck]",
            "[vmain][duck]amix=inputs=2:duration=first:normalize=0[withmus]",
        ]
        cur = "withmus"
    if si is not None:
        labels = [f"p{k}" for k in range(len(pops))]
        graph.append(f"[{si}:a]aresample=48000,asplit={len(pops)}" + "".join(f"[{l}]" for l in labels))
        for l, t in zip(labels, pops):
            ms = int(t * 1000)
            graph.append(f"[{l}]adelay={ms}|{ms}[{l}d]")
        graph.append(f"[{cur}]" + "".join(f"[{l}d]" for l in labels) + f"amix=inputs={len(pops) + 1}:duration=first:normalize=0[withsfx]")
        cur = "withsfx"
    norm = loudnorm_filter(args, graph, cur, total, clip_dir, cfg["audio"]["loudness_lufs"])
    graph.append(f"[{cur}]{norm},aresample=48000[a]")

    out = clip_dir / "final.mp4"
    run(
        ["ffmpeg", "-y", "-v", "error", *args,
         "-filter_complex", ";".join([video, *graph]),
         "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
         "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-r", fps,
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "final.mp4"],
        cwd=clip_dir,
    )
    # a still from the first big-number scene, for a quick visual check
    probe_t = next((st["start"] + 0.6 for st, sc in zip(timings["scenes"], script["scenes"]) if sc.get("big_number")), 1.0)
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{probe_t:.2f}", "-i", "final.mp4", "-frames:v", "1", "-q:v", "3", "preview.jpg"], cwd=clip_dir)

    dur = ffprobe_duration(out)
    log(f"  final.mp4 · {dur:.1f} วินาที · {out.stat().st_size / 1e6:.1f} MB" + (f" · เพลง {music.name}" if music else ""))
    return out
