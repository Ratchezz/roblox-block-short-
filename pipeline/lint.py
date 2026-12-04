"""Check a script.json against the channel rules before spending voice credits.

    python -m pipeline.lint output/<clip>/script.json
"""
from __future__ import annotations

import sys
from pathlib import Path

from .common import DIGITS_RE, load_config, load_json, load_kit, utf8_console, visible_len
from .s04_captions import CLAUSE_RE
from .titles import load_formulas, usage

REQUIRED_TOP = ["topic", "title", "title_formula", "slug", "hook_text", "description", "scenes", "sources"]
REQUIRED_SCENE = ["id", "narration", "action", "set", "camera"]
PLAIN_SETS = {"studio", "city_roundabout", "park", "bedroom"}
PLAIN_ACTIONS = {"idle", "talk", "point_at_camera", "point_side", "nod", "shake_head", "thinking", "shrug", "look_around"}


def plain_scene(sc: dict) -> bool:
    return (not sc.get("fx") and not sc.get("props")
            and sc.get("set") in PLAIN_SETS and sc.get("action") in PLAIN_ACTIONS)


def check(script: dict, cfg: dict | None = None, kit: dict | None = None) -> tuple[list[str], list[str]]:
    cfg = cfg or load_config()
    kit = kit or load_kit()
    errors: list[str] = []
    warnings: list[str] = []

    for key in REQUIRED_TOP:
        if key not in script:
            errors.append(f"ไม่มีช่อง '{key}'")
    scenes = [s for s in script.get("scenes", []) if not s.get("is_outro")]
    if not 4 <= len(scenes) <= 12:
        warnings.append(f"มี {len(scenes)} ฉาก (ปกติ 5–9)")

    formula_ids = {f["id"] for f in load_formulas()}
    if script.get("title_formula") not in formula_ids:
        errors.append(f"title_formula '{script.get('title_formula')}' ไม่อยู่ใน config/title_formulas.json")
    elif script.get("title_formula") in usage(cfg)["blocked"]:
        warnings.append(f"สูตรชื่อ '{script['title_formula']}' ใช้เกินโควตาแล้ว (เสี่ยงคอนเทนต์ซ้ำซาก)")
    if visible_len(script.get("title", "")) > 90:
        errors.append("ชื่อคลิปยาวเกิน (YouTube ตัดที่ 100 ตัวอักษร)")

    source_ids = {s.get("id") for s in script.get("sources", [])}
    for src in script.get("sources", []):
        if not str(src.get("url", "")).startswith("http"):
            errors.append(f"แหล่งอ้างอิง {src.get('id')} ไม่มี URL")

    for sc in script.get("scenes", []):
        for key in ("fx", "props"):
            names = sc.get(key, [])
            if not isinstance(names, list):
                errors.append(f"ฉาก {sc.get('id')}: {key} ต้องเป็นรายการ")
                continue
            for name in names:
                if not isinstance(name, str) or name not in kit.get(key, {}):
                    errors.append(f"ฉาก {sc.get('id')}: {key} '{name}' ไม่อยู่ใน config/scene_kit.json")

    plain = [plain_scene(sc) for sc in scenes]
    start = 0
    for end, is_plain in enumerate([*plain, False]):
        if not is_plain:
            if end - start >= 2:
                first_id = scenes[start].get("id", start + 1)
                last_id = scenes[end - 1].get("id", end)
                warnings.append(f"ภาพไม่สื่อ: ฉาก {first_id}–{last_id} มีแต่พิธีกรยืนพูด")
            start = end + 1
    if sum(plain) * 3 > len(scenes):
        warnings.append(f"ภาพไม่สื่อ: {sum(plain)} จาก {len(scenes)} ฉากมีแต่พิธีกรยืนพูด (เกินหนึ่งในสาม)")

    total_chars = 0
    for sc in scenes:
        sid = sc.get("id")
        for key in REQUIRED_SCENE:
            if key not in sc:
                errors.append(f"ฉาก {sid}: ไม่มีช่อง '{key}'")
        text = sc.get("narration", "")
        total_chars += visible_len(text)
        if DIGITS_RE.search(text):
            errors.append(f"ฉาก {sid}: มีตัวเลขในบทพากย์ — เขียนเป็นคำอ่าน แล้วใส่ตัวเลขจริงใน big_number")
        if visible_len(text) > 90:
            warnings.append(f"ฉาก {sid}: บทยาว {visible_len(text)} ตัวอักษร (ควรสั้น 1–2 ประโยค)")
        en = (sc.get("narration_en") or "").strip()
        if cfg["captions"].get("en_enabled", True):
            if not en:
                errors.append(f"ฉาก {sid}: ไม่มี narration_en (ซับอังกฤษบรรทัดล่าง)")
            else:
                n_en = len([p for p in CLAUSE_RE.split(en) if p.strip()])
                n_th = len(text.split())
                if n_en != n_th:
                    warnings.append(f"ฉาก {sid}: ซับอังกฤษมี {n_en} ท่อน แต่บทไทยมี {n_th} ท่อน "
                                    "(ใส่ , . ? ให้ตรงกับช่องว่างในบทไทย จะได้ขึ้นตรงจังหวะ)")
                if len(en) > 120:
                    warnings.append(f"ฉาก {sid}: ซับอังกฤษยาว {len(en)} ตัวอักษร (ควรไม่เกิน ~120)")
        for key, pool in (("action", kit["actions"]), ("set", kit["sets"]), ("camera", kit["cameras"])):
            if sc.get(key) not in pool:
                errors.append(f"ฉาก {sid}: {key} '{sc.get(key)}' ไม่อยู่ใน config/scene_kit.json")
        if sc.get("action") == "serious_stare":
            warnings.append(f"ฉาก {sid}: serious_stare สงวนไว้ตอนปิดท้าย")
        refs = sc.get("source_ids") or []
        for ref in refs:
            if ref not in source_ids:
                errors.append(f"ฉาก {sid}: อ้างแหล่ง {ref} ที่ไม่มีใน sources")
        if sc.get("big_number") and not refs:
            errors.append(f"ฉาก {sid}: มีตัวเลข {sc['big_number']} แต่ไม่ได้อ้างแหล่ง (ห้ามแต่ง)")

    est = total_chars / cfg["script"]["chars_per_sec"] + 3
    if est > 60:
        warnings.append(f"ประมาณ {est:.0f} วินาที — ยาวเกิน 60 วินาที")
    elif est < 25:
        warnings.append(f"ประมาณ {est:.0f} วินาที — สั้นไป")
    return errors, warnings


def main() -> None:
    utf8_console()
    path = Path(sys.argv[1])
    errors, warnings = check(load_json(path))
    for w in warnings:
        print(f"เตือน: {w}")
    for e in errors:
        print(f"ผิด: {e}")
    print("ผ่าน" if not errors else f"ไม่ผ่าน ({len(errors)} จุด)")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
