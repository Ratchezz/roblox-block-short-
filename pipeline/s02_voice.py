"""Stage 2 — script.json → voice_full.wav + timings.json

Voice sources (config voice.tts or --tts):
  magnific    ElevenLabs inside the Magnific website. This stage writes voice_script.txt
              (one line per scene), then waits until someone saves the generated audio as
              output/<clip>/voice.mp3 (or .wav/.m4a). Word timings come from Whisper.
  edge        Free Microsoft voice for testing the pipeline only — never publish it.
  elevenlabs  ElevenLabs API directly (needs ELEVENLABS_API_KEY + ELEVENLABS_VOICE_ID).

The fixed outro ("แชร์ความรู้นี้ไปให้เพื่อนของคุณ") is reused from assets/voice/outro.mp3
when that file exists, so it sounds the same in every clip.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import wave
from pathlib import Path

from . import align
from .common import ASSETS_DIR, StageError, WaitingForInput, ffprobe_duration, find_audio, load_json, log, save_json, to_wav, thai_words

VOICE_ASSETS = ASSETS_DIR / "voice"


# ---------------------------------------------------------------- synthesis
async def _edge(text: str, voice: str, rate: str, out: Path) -> list[dict]:
    import edge_tts

    comm = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    words: list[dict] = []
    with open(out, "wb") as fh:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                fh.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 1e7
                words.append({"text": chunk["text"], "start": start, "end": start + chunk["duration"] / 1e7})
    return words


def synth_edge(text: str, out: Path, cfg: dict) -> list[dict]:
    v = cfg["voice"]
    return asyncio.run(_edge(text, v["edge_voice"], v["edge_rate"], out))


def synth_elevenlabs(text: str, out: Path, cfg: dict) -> list[dict]:
    import requests

    key, voice_id = os.environ.get("ELEVENLABS_API_KEY"), os.environ.get("ELEVENLABS_VOICE_ID")
    if not key or not voice_id:
        raise StageError("ต้องตั้ง ELEVENLABS_API_KEY และ ELEVENLABS_VOICE_ID ใน .env")
    v = cfg["voice"]
    resp = requests.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/with-timestamps",
        params={"output_format": v["elevenlabs_output_format"]},
        headers={"xi-api-key": key},
        json={
            "text": text,
            "model_id": v["elevenlabs_model"],
            "voice_settings": {"stability": v["stability"], "similarity_boost": v["similarity_boost"]},
        },
        timeout=300,
    )
    if resp.status_code != 200:
        raise StageError(f"ElevenLabs {resp.status_code}: {resp.text[:500]}")
    data = resp.json()
    out.write_bytes(base64.b64decode(data["audio_base64"]))
    al = data.get("alignment") or {}
    return [
        {"text": c, "start": s, "end": e}
        for c, s, e in zip(al.get("characters", []), al.get("character_start_times_seconds", []), al.get("character_end_times_seconds", []))
    ]


# ---------------------------------------------------------------- wav helpers
def _concat_wavs(parts: list[Path | float], dst: Path, rate: int = 48000) -> None:
    """parts: wav paths (48 kHz mono s16) or seconds of silence."""
    with wave.open(str(dst), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        for part in parts:
            if isinstance(part, (int, float)):
                out.writeframes(b"\x00\x00" * int(rate * part))
            else:
                with wave.open(str(part), "rb") as src:
                    out.writeframes(src.readframes(src.getnframes()))


def _outro_words(outro_wav: Path, text: str, cfg: dict) -> list[dict]:
    cache = VOICE_ASSETS / "outro_words.json"
    if cache.exists() and cache.stat().st_mtime >= outro_wav.stat().st_mtime:
        return load_json(cache)
    dur = ffprobe_duration(outro_wav)
    try:
        raw = align.whisper_words(outro_wav, cfg["voice"]["whisper_model"], cfg["voice"]["whisper_device"], text)
        words, _ = align.align([text], raw, dur)
        words = words[0]
    except Exception as exc:  # whisper missing → spread evenly
        log(f"  จับเวลาประโยคปิดท้ายไม่ได้ ({exc}) — แบ่งเวลาเท่าๆ กัน")
        toks = thai_words(text)
        step = dur / max(len(toks), 1)
        words = [{"text": w, "start": i * step, "end": (i + 1) * step} for i, w in enumerate(toks)]
    save_json(cache, words)
    return words


# ---------------------------------------------------------------- stage
def run_stage(clip_dir: Path, cfg: dict, tts: str | None = None) -> None:
    tts = tts or cfg["voice"]["tts"]
    script = load_json(clip_dir / "script.json")
    scenes = script["scenes"]

    outro_asset = find_audio(VOICE_ASSETS, "outro") if tts != "edge" else None
    main_scenes = [s for s in scenes if not (outro_asset and s.get("is_outro"))]
    text = "\n".join(s["narration"].strip() for s in main_scenes)
    (clip_dir / "voice_script.txt").write_text(text + "\n", encoding="utf-8")

    audio = find_audio(clip_dir, "voice")
    words_file = clip_dir / "voice_words.json"
    prev = load_json(words_file) if words_file.exists() else {}
    if "text" in prev:  # the spoken text the audio was made/aligned from
        stale = prev["text"].strip() != text.strip()
    else:  # older clips: fall back to file times
        stale = bool(audio) and (clip_dir / "script.json").stat().st_mtime > audio.stat().st_mtime
    if audio and stale:
        generated = prev.get("source") in ("edge", "elevenlabs")
        if generated:  # we made it ourselves → just make it again
            audio.unlink()
            words_file.unlink()
            audio = None
        else:
            log("  เตือน: บทถูกแก้หลังเจนเสียง — ถ้าแก้คำพูด ต้องเจนเสียงใหม่ใน Magnific")
    if audio is None:
        if tts == "edge":
            audio = clip_dir / "voice.mp3"
            log("  สร้างเสียงทดสอบด้วย edge-tts (ห้ามใช้ลงคลิปจริง) ...")
            save_json(words_file, {"source": "edge", "text": text, "words": synth_edge(text, audio, cfg)})
        elif tts == "elevenlabs":
            audio = clip_dir / "voice.mp3"
            log("  สร้างเสียงด้วย ElevenLabs API ...")
            save_json(words_file, {"source": "elevenlabs", "text": text, "words": synth_elevenlabs(text, audio, cfg)})
        else:
            outro_note = "" if outro_asset else (
                "\n(ยังไม่มี assets/voice/outro.mp3 — บทนี้จึงรวมประโยคปิดท้ายไว้ด้วย "
                "ถ้าเจนประโยคปิดท้ายแยกเก็บไว้ คลิปต่อๆ ไปจะใช้เสียงเดิมทุกครั้ง)"
            )
            vcfg = cfg["voice"]
            raise WaitingForInput(
                "รอไฟล์เสียงจาก ElevenLabs ใน Magnific "
                f"(magnific.com/app/voiceover-generator · {vcfg.get('magnific_model', 'ElevenLabs')} · "
                f"เสียง {vcfg.get('magnific_voice', '?')} ใน My voices):\n"
                f"  1. เอาข้อความใน {clip_dir / 'voice_script.txt'} ไปเจนเสียง (บรรทัดละฉาก)\n"
                f"  2. บันทึกไฟล์เป็น {clip_dir / 'voice.mp3'}\n"
                f"  3. รันต่อ: python run.py --clip \"{clip_dir}\"" + outro_note
            )

    main_wav = to_wav(audio, clip_dir / "voice_main.wav")
    main_dur = ffprobe_duration(main_wav)

    if words_file.exists() and words_file.stat().st_mtime >= audio.stat().st_mtime:
        src = load_json(words_file)
    else:
        log(f"  จับเวลาคำต่อคำด้วย Whisper ({cfg['voice']['whisper_model']}) ...")
        raw = align.whisper_words(main_wav, cfg["voice"]["whisper_model"], cfg["voice"]["whisper_device"], text)
        src = {"source": "whisper", "text": text, "words": raw}
        save_json(words_file, src)

    scene_words, matched = align.align([s["narration"] for s in main_scenes], src["words"], main_dur)
    log(f"  จับคู่บทกับเสียงได้ {matched:.0%} ({src['source']})")
    if matched < 0.5:
        log("  เตือน: จับคู่ได้น้อย — ไฟล์เสียงอาจไม่ตรงกับบท หรือเสียงอ่านผิด ลองเช็กก่อนโพสต์")

    parts: list[Path | float] = [main_wav]
    total = main_dur
    if outro_asset:
        outro_wav = to_wav(outro_asset, clip_dir / "voice_outro.wav")
        gap = cfg["voice"]["outro_gap_sec"]
        offset = main_dur + gap
        outro_scene = next(s for s in scenes if s.get("is_outro"))
        ow = _outro_words(outro_wav, outro_scene["narration"], cfg)
        scene_words.append([{**w, "start": w["start"] + offset, "end": w["end"] + offset} for w in ow])
        parts += [gap, outro_wav]
        total = offset + ffprobe_duration(outro_wav)

    _concat_wavs(parts, clip_dir / "voice_full.wav")
    windows = align.scene_windows(scene_words, total)
    tail = cfg["video"]["tail_sec"]
    timings = {
        "audio": "voice_full.wav",
        "duration": round(total, 3),
        "video_duration": round(total + tail, 3),
        "source": src["source"],
        "matched": round(matched, 3),
        "scenes": [
            {"id": sc["id"], "start": round(a, 3), "end": round(b + (tail if i == len(scenes) - 1 else 0), 3), "words": ws}
            for i, (sc, (a, b), ws) in enumerate(zip(scenes, windows, scene_words))
        ],
    }
    # rewrite only on change: a new mtime would make the (slow) 3D render look stale
    tpath = clip_dir / "timings.json"
    if not tpath.exists() or load_json(tpath) != json.loads(json.dumps(timings)):
        save_json(tpath, timings)
    log(f"  เสียงยาว {total:.1f} วินาที · คลิปยาว {total + tail:.1f} วินาที")
