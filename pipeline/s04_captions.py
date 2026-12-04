"""Stage 4 — script.json + timings.json → captions.ass

Everything drawn on top of the video is one ASS subtitle file, burned in by ffmpeg/libass
(HarfBuzz shapes Thai correctly):
  - word-pop captions (a few Thai words at a time, popping in as they are spoken)
  - an English line under them (scene's narration_en, one clause at a time, timed to the Thai phrase)
  - hook text in the first seconds, on_screen_text per scene
  - big numbers with their unit
  - faint floating "?" marks in the background
"""
from __future__ import annotations

import re
from pathlib import Path

from .common import hex_to_rgb, load_json, log, visible_len


def ass_color(hex_color: str, alpha: int = 0) -> str:
    r, g, b = hex_to_rgb(hex_color)
    return f"&H{alpha:02X}{b:02X}{g:02X}{r:02X}"


def ass_time(sec: float) -> str:
    sec = max(sec, 0.0)
    cs = int(round(sec * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def esc(text: str) -> str:
    return text.replace("\\", "＼").replace("{", "｛").replace("}", "｝").replace("\n", " ")


# Thai number words (and กี่): never end a caption chunk on one, so "เก้า|สิบมิลลิลิตร" or
# "หนึ่ง|พันล้านปี" can't happen; the number moves to the next chunk together with its unit.
GLUE_RE = re.compile(r"^(?:ศูนย์|หนึ่ง|สอง|สาม|สี่|ห้า|หก|เจ็ด|แปด|เก้า|สิบ|ยี่|เอ็ด|ร้อย|พัน|หมื่น|แสน|ล้าน|จุด|ครึ่ง|กี่)+$")


def chunk_words(words: list[dict], max_chars: int) -> list[list[dict]]:
    chunks: list[list[dict]] = []
    cur: list[dict] = []
    for w in words:
        width = sum(visible_len(x["text"]) for x in cur)
        if cur and width + visible_len(w["text"]) > max_chars:
            k = len(cur)  # break before cur[k]; step back over trailing number words
            while k > 0 and GLUE_RE.match(cur[k - 1]["text"].strip()):
                k -= 1
            if k == 0:  # the whole chunk is one number: break where it is
                k = len(cur)
            chunks.append(cur[:k])
            cur = cur[k:]
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


def header(cfg: dict) -> str:
    c = cfg["captions"]
    W, H = cfg["video"]["width"], cfg["video"]["height"]
    font = c["font_name"]
    white, black = ass_color(c["color"]), ass_color(c["outline_color"])
    shadow = ass_color("#000000", 0x80)
    styles = [
        # name, size, primary, outline, back, border_style, outline, shadow
        ("Caption", c["size"], white, black, shadow, 1, c["outline"], c["shadow"]),
        ("Hook", c["hook_size"], white, ass_color(c["hook_box_color"]), shadow, 3, 18, 0),
        ("Note", int(c["hook_size"] * 0.8), white, ass_color("#000000", 0x40), shadow, 3, 14, 0),
        ("Big", c["big_number_size"], ass_color(c["big_number_color"]), black, shadow, 1, 12, 5),
        ("Unit", c["unit_size"], white, black, shadow, 1, 8, 3),
        ("Deco", 520, ass_color("#FFFFFF", 0xD8), black, shadow, 1, 0, 0),
        ("SubEn", c.get("en_size", 56), ass_color(c.get("en_color", "#FFFFFF")), black, shadow, 1,
         c.get("en_outline", 6), 2),
    ]
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {W}",
        f"PlayResY: {H}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
    ]
    for name, size, prim, outl, back, bs, ol, sh in styles:
        lines.append(f"Style: {name},{font},{size},{prim},{prim},{outl},{back},-1,0,0,0,100,100,0,0,{bs},{ol},{sh},5,60,60,0,1")
    lines += ["", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    return "\n".join(lines)


def dialogue(layer: int, start: float, end: float, style: str, text: str) -> str:
    return f"Dialogue: {layer},{ass_time(start)},{ass_time(end)},{style},,0,0,0,,{text}"


POP = r"\fscx55\fscy55\t(0,90,\fscx112\fscy112)\t(90,170,\fscx100\fscy100)"
CLAUSE_RE = re.compile(r"(?<=[,.;:?!])\s+")


def phrase_starts(narration: str, words: list[dict], fallback: float) -> list[float]:
    """Start time of each space-separated Thai phrase, read off the aligned words."""
    phrases = narration.split()
    ends, pos = [], 0
    for p in phrases:
        pos += len(p)
        ends.append(pos)
    starts: list[float | None] = [None] * len(phrases)
    cum, k = 0, 0
    for w in words:
        while k < len(ends) - 1 and cum >= ends[k]:
            k += 1
        if starts[k] is None:
            starts[k] = w["start"]
        cum += len(w["text"].replace(" ", ""))
    prev = fallback
    for i, s in enumerate(starts):  # phrases the aligner gave no word to: reuse the previous start
        starts[i] = prev = max(prev, s if s is not None else prev)
    return starts  # type: ignore[return-value]


def english_segments(sc: dict, st: dict, min_sec: float) -> list[tuple[float, float, str]]:
    """Split narration_en at clause punctuation; each clause shows while its Thai phrase is spoken.

    Clause count == Thai phrase count → exact timing per phrase; otherwise the clauses share the
    scene's speech time by length. Clauses shorter than min_sec merge into a neighbour.
    """
    text = (sc.get("narration_en") or "").strip()
    if not text:
        return []
    parts = [p.strip() for p in CLAUSE_RE.split(text) if p.strip()]
    a, b = st["start"], st["end"] - 0.02
    words = st["words"]
    t0 = words[0]["start"] if words else a
    if len(parts) == len(sc.get("narration", "").split()) and words:
        starts = phrase_starts(sc["narration"], words, t0)
    else:
        weights = [max(len(p), 1) for p in parts]
        span = max(b - t0, 0.1)
        starts, acc = [], t0
        for wgt in weights:
            starts.append(acc)
            acc += span * wgt / sum(weights)
    segs = [[starts[i], starts[i + 1] if i + 1 < len(parts) else b, parts[i]] for i in range(len(parts))]
    merged: list[list] = []
    for seg in segs:
        if merged and merged[-1][1] - merged[-1][0] < min_sec:
            merged[-1] = [merged[-1][0], seg[1], f"{merged[-1][2]} {seg[2]}"]
        else:
            merged.append(seg)
    if len(merged) > 1 and merged[-1][1] - merged[-1][0] < min_sec:
        last = merged.pop()
        merged[-1] = [merged[-1][0], last[1], f"{merged[-1][2]} {last[2]}"]
    return [(s, e, t) for s, e, t in merged if e > s]


def build(script: dict, timings: dict, cfg: dict) -> str:
    c = cfg["captions"]
    W, H = cfg["video"]["width"], cfg["video"]["height"]
    cx = W // 2
    total = timings["video_duration"]
    events: list[str] = []

    # faint floating question marks behind everything
    if c.get("decor", True):
        for x, y0, y1, rot in ((200, 1500, 1250, -14), (880, 700, 420, 12), (560, 2050, 1800, 4)):
            events.append(dialogue(0, 0, total, "Deco", rf"{{\an5\move({x},{y0},{x},{y1})\frz{rot}}}?"))

    big_y = c["big_number_y_with_host"] if cfg["render"].get("use_3d") else c["big_number_y"]
    scenes = {s["id"]: s for s in script["scenes"]}
    for i, st in enumerate(timings["scenes"]):
        sc = scenes[st["id"]]
        a, b = st["start"], st["end"]

        # hook (first scene) or small on-screen note (other scenes)
        if i == 0 and script.get("hook_text"):
            events.append(dialogue(3, 0.05, min(3.3, b), "Hook", rf"{{\an5\pos({cx},{int(H * c['hook_y'])}){POP}}}{esc(script['hook_text'])}"))
        elif sc.get("on_screen_text"):
            # with the 3D host the big number moves up to the note's height, so the note goes above it
            note_y = c["hook_y"]
            if cfg["render"].get("use_3d") and (sc.get("big_number") or {}).get("value"):
                note_y = c.get("note_y_with_number", 0.085)
            events.append(dialogue(3, a + 0.05, b - 0.05, "Note", rf"{{\an5\pos({cx},{int(H * note_y)}){POP}}}{esc(sc['on_screen_text'])}"))

        # big number + unit
        bn = sc.get("big_number")
        if bn and bn.get("value"):
            value = str(bn["value"])
            scale = min(100, int(100 * 7 / max(visible_len(value), 1)))
            y = int(H * big_y)
            events.append(dialogue(
                4, a + 0.1, b - 0.02, "Big",
                rf"{{\an5\pos({cx},{y})\fad(0,120)\fscx{scale * 0.5:.0f}\fscy{scale * 0.5:.0f}"
                rf"\t(0,120,\fscx{scale * 1.15:.0f}\fscy{scale * 1.15:.0f})\t(120,220,\fscx{scale}\fscy{scale})}}{esc(value)}",
            ))
            if bn.get("unit"):
                events.append(dialogue(
                    4, a + 0.2, b - 0.02, "Unit",
                    rf"{{\an5\pos({cx},{y + int(c['big_number_size'] * 0.75)})\fad(80,120)}}{esc(bn['unit'])}",
                ))

        # word-pop captions
        chunks = chunk_words(st["words"], c["max_chars"])
        for k, ch in enumerate(chunks):
            start = ch[0]["start"]
            end = chunks[k + 1][0]["start"] if k + 1 < len(chunks) else min(ch[-1]["end"] + 0.35, b)
            end = max(end, start + 0.25)
            text = "".join(w["text"] for w in ch)
            events.append(dialogue(5, start, end, "Caption", rf"{{\an5\pos({cx},{int(H * c['y'])}){POP}}}{esc(text)}"))

        # English line under the Thai (top-anchored, so a 2-line clause grows downward)
        if c.get("en_enabled", True):
            for s, e, text in english_segments(sc, st, c.get("en_min_sec", 1.1)):
                events.append(dialogue(
                    5, s, e, "SubEn", rf"{{\an8\q0\pos({cx},{int(H * c.get('en_y', 0.683))})\fad(60,60)}}{esc(text)}"
                ))

    return header(cfg) + "\n" + "\n".join(events) + "\n"


def run_stage(clip_dir: Path, cfg: dict) -> None:
    script = load_json(clip_dir / "script.json")
    timings = load_json(clip_dir / "timings.json")
    (clip_dir / "captions.ass").write_text(build(script, timings, cfg), encoding="utf-8-sig")
    n = sum(len(chunk_words(s["words"], cfg["captions"]["max_chars"])) for s in timings["scenes"])
    log(f"  ซับ {n} ท่อน")
