"""รู้ไหมใครถาม — make one Short.

    python run.py "หัวข้อ"                      # new clip (script → voice → visuals → captions → assemble)
    python run.py --clip output/2026-12-03_x   # continue a clip from where it stopped
    python run.py --clip ... --from captions   # redo from a stage
    python run.py --clip ... --tts edge        # test voice (never publish it)

Exit codes: 0 done · 1 error · 3 waiting for a human (script to write / voice file to save)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pipeline import s01_script, s02_voice, s03_visuals, s04_captions, s05_assemble
from pipeline.common import ROOT, StageError, WaitingForInput, find_audio, load_config, load_env, log

STAGES = ["script", "voice", "visuals", "captions", "assemble"]


def stage_output(stage: str, clip: Path) -> Path:
    return {
        "script": clip / "script.json",
        "voice": clip / "timings.json",
        "visuals": clip / "bg" / ".done",
        "captions": clip / "captions.ass",
        "assemble": clip / "final.mp4",
    }[stage]


def is_fresh(stage: str, clip: Path, prev_mtime: float) -> bool:
    """Output exists and is newer than everything it was made from."""
    out = stage_output(stage, clip)
    if not out.exists():
        return False
    deps = [prev_mtime]
    if stage == "voice":
        audio = find_audio(clip, "voice")
        deps.append(audio.stat().st_mtime if audio else float("inf"))
    if stage == "captions":  # captions also read script.json (notes, big numbers, English line)
        deps.append((clip / "script.json").stat().st_mtime)
    return out.stat().st_mtime >= max(deps)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="รู้ไหมใครถาม — auto Shorts")
    ap.add_argument("topic", nargs="?", help="หัวข้อ/คำถามของคลิป")
    ap.add_argument("--clip", help="โฟลเดอร์คลิปใน output/ ที่จะทำต่อ")
    ap.add_argument("--from", dest="from_stage", choices=STAGES, help="เริ่มใหม่ตั้งแต่ขั้นนี้")
    ap.add_argument("--tts", choices=["magnific", "edge", "elevenlabs"], help="แหล่งเสียง (ค่าเริ่มต้นจาก config)")
    ap.add_argument("--backend", choices=["auto", "session", "api"], default="auto", help="ใครเขียนบท")
    ap.add_argument("--draft", action="store_true", help="พื้นหลังความละเอียดครึ่งเดียว เร็วขึ้น")
    ap.add_argument("--yes", action="store_true", help="ไม่ต้องหยุดให้ตรวจบทที่ API เขียน")
    args = ap.parse_args()

    load_env()
    cfg = load_config()
    clip = Path(args.clip).resolve() if args.clip else None
    if clip is None and not args.topic:
        ap.error("ใส่หัวข้อ หรือ --clip")
    if clip is not None and not clip.exists():
        ap.error(f"ไม่พบ {clip}")

    forced = set(STAGES[STAGES.index(args.from_stage):]) if args.from_stage else set()
    prev_mtime = 0.0
    ran = False
    try:
        for stage in STAGES:
            # the script stage always runs: it is cheap and (re)validates Claude-written scripts
            if stage != "script" and stage not in forced and is_fresh(stage, clip, prev_mtime):
                prev_mtime = stage_output(stage, clip).stat().st_mtime
                continue
            if stage != "script":
                ran = True
            log(f"[{stage}]")
            if stage == "script":
                had_script = clip is not None and (clip / "script.json").exists()
                clip = s01_script.run_stage(args.topic, clip, cfg, args.backend)
                if not had_script and not args.yes:
                    log(f"\nตรวจบทก่อนเจนเสียง: {clip / 'script.json'}\nแล้วรันต่อ: python run.py --clip \"{clip}\"")
                    return 3
            elif stage == "voice":
                s02_voice.run_stage(clip, cfg, args.tts)
            elif stage == "visuals":
                s03_visuals.run_stage(clip, cfg, args.draft)
                (clip / "bg" / ".done").write_text("ok", encoding="utf-8")
            elif stage == "captions":
                s04_captions.run_stage(clip, cfg)
            elif stage == "assemble":
                s05_assemble.run_stage(clip, cfg)
            prev_mtime = stage_output(stage, clip).stat().st_mtime
    except WaitingForInput as exc:
        log(f"\n⏸ {exc}")
        return 3
    except StageError as exc:
        log(f"\n✗ {exc}")
        return 1

    log(f"\n{'เสร็จ' if ran else 'คลิปนี้เสร็จอยู่แล้ว (ใช้ --from เพื่อทำใหม่)'}: {clip / 'final.mp4'}")
    try:
        log(f"(โฟลเดอร์: {clip.relative_to(ROOT)})")
    except ValueError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
