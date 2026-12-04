"""Word timings for Thai narration.

The voice comes from the Magnific web UI, which gives no timestamps. We run Whisper
locally to get rough word times, then align them to the *known* script character by
character (difflib). Unmatched stretches (e.g. Whisper wrote "90" where the script says
"เก้าสิบ") are interpolated, so every script word gets a start/end even when the
transcription is imperfect.
"""
from __future__ import annotations

import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

from .common import thai_words

CHAR_SEC = 0.075  # typical Thai char duration, used only at scene edges


def _norm(ch: str) -> str:
    if ch.isspace():
        return ""
    cat = unicodedata.category(ch)
    if cat[0] in ("P", "S", "Z", "C"):
        return ""
    return ch.lower()


def _char_times(words: list[dict]) -> tuple[str, list[float]]:
    chars: list[str] = []
    times: list[float] = []
    for w in words:
        kept = [c for c in w["text"] if _norm(c)]
        if not kept:
            continue
        span = max(float(w["end"]) - float(w["start"]), 0.01)
        for i, c in enumerate(kept):
            chars.append(_norm(c))
            times.append(float(w["start"]) + span * i / len(kept))
    return "".join(chars), times


def _fill(times: list[float | None], total: float) -> list[float]:
    n = len(times)
    known = [i for i, v in enumerate(times) if v is not None]
    if not known:
        return [total * i / max(n, 1) for i in range(n)]
    out = list(times)
    first, last = known[0], known[-1]
    for i in range(first):  # before the first match: spread from 0
        out[i] = out[first] * i / max(first, 1)
    for i in range(last + 1, n):  # after the last match: spread to the end
        out[i] = out[last] + (total - out[last]) * (i - last) / (n - last)
    for a, b in zip(known, known[1:]):
        for i in range(a + 1, b):
            out[i] = out[a] + (out[b] - out[a]) * (i - a) / (b - a)
    for i in range(1, n):  # never go backwards
        out[i] = max(out[i], out[i - 1])
    return out  # type: ignore[return-value]


def align(scene_texts: list[str], words: list[dict], total: float) -> tuple[list[list[dict]], float]:
    """Return per-scene word lists [{text,start,end}] and the share of script chars matched."""
    script_chars: list[str] = []
    owner: list[tuple[int, int]] = []
    scene_words: list[list[str]] = []
    for si, text in enumerate(scene_texts):
        ws = thai_words(text)
        scene_words.append(ws)
        for wi, w in enumerate(ws):
            for c in w:
                n = _norm(c)
                if n:
                    script_chars.append(n)
                    owner.append((si, wi))

    a = "".join(script_chars)
    b, src_times = _char_times(words)
    raw: list[float | None] = [None] * len(a)
    matched = 0
    for blk in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            raw[blk.a + k] = src_times[blk.b + k]
        matched += blk.size
    t = _fill(raw, total)

    spans: dict[tuple[int, int], list[int]] = {}
    for idx, key in enumerate(owner):
        spans.setdefault(key, [idx, idx])[1] = idx

    result: list[list[dict]] = [[] for _ in scene_texts]
    for (si, wi), (i0, i1) in sorted(spans.items()):
        start = t[i0]
        if i1 + 1 < len(t) and owner[i1 + 1][0] == si:
            end = t[i1 + 1]
        else:  # last word of a scene: don't swallow the pause before the next scene
            end = min(t[i1] + CHAR_SEC * 2, t[i1 + 1] if i1 + 1 < len(t) else total)
        result[si].append({"text": scene_words[si][wi], "start": round(start, 3), "end": round(max(end, start + 0.05), 3)})
    return result, (matched / len(a) if a else 0.0)


def _load_16k(audio: Path):
    """Decode with ffmpeg to 16 kHz mono float32 (skips faster-whisper's PyAV decoder,
    which breaks whenever PyAV changes its open() signature)."""
    import subprocess

    import numpy as np

    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(audio), "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
        check=True, capture_output=True,
    ).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def whisper_words(audio: Path, model_size: str = "small", device: str = "cpu", prompt: str | None = None) -> list[dict]:
    from faster_whisper import WhisperModel

    model = WhisperModel(model_size, device=device, compute_type="int8" if device == "cpu" else "float16")
    segments, _info = model.transcribe(
        _load_16k(audio),
        language="th",
        word_timestamps=True,
        beam_size=5,
        vad_filter=False,
        initial_prompt=(prompt or "")[:400] or None,  # biases spelling toward the script
    )
    words = []
    for seg in segments:
        for w in seg.words or []:
            words.append({"text": w.word.strip(), "start": float(w.start), "end": float(w.end)})
    return words


def scene_windows(scene_words: list[list[dict]], total: float) -> list[tuple[float, float]]:
    """Cut points between scenes: just before the next scene's first word."""
    starts = [0.0]
    for i in range(1, len(scene_words)):
        prev_end = scene_words[i - 1][-1]["end"] if scene_words[i - 1] else starts[-1]
        cur_start = scene_words[i][0]["start"] if scene_words[i] else prev_end
        cut = max(prev_end + 0.05, cur_start - 0.15)
        starts.append(min(cut, cur_start))
    ends = starts[1:] + [total]
    return list(zip(starts, ends))
