"""Stage 1 — topic → script.json

Backends:
  session  Claude Code (in chat) researches and writes script.json itself, following CLAUDE.md.
           This stage then only validates and finalizes the file.
  api      Unattended: Claude API with web search (needs ANTHROPIC_API_KEY in .env).
  auto     api if a key is set, else session.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import lint
from .common import StageError, WaitingForInput, load_kit, log, new_clip_dir, save_json, load_json
from .titles import load_formulas, usage

MODEL_FALLBACK_BETA = "server-side-fallback-2026-07-01"


# ---------------------------------------------------------------- schema
def script_schema(kit: dict) -> dict:
    formula_ids = [f["id"] for f in load_formulas()]
    visual_arrays = {}
    for key in ("fx", "props"):
        names = list(kit.get(key, {}))
        visual_arrays[key] = (
            {"type": "array", "items": {"type": "string", "enum": names}} if names
            else {"type": "array", "items": {"type": "string"}, "maxItems": 0}
        )
    scene = {
        "type": "object",
        "properties": {
            "id": {"type": "integer"},
            "narration": {"type": "string"},
            "narration_en": {"type": "string"},
            "on_screen_text": {"type": ["string", "null"]},
            "big_number": {
                "anyOf": [
                    {"type": "null"},
                    {
                        "type": "object",
                        "properties": {"value": {"type": "string"}, "unit": {"type": "string"}},
                        "required": ["value", "unit"],
                        "additionalProperties": False,
                    },
                ]
            },
            "action": {"type": "string", "enum": [a for a in kit["actions"] if a != "serious_stare"]},
            "set": {"type": "string", "enum": list(kit["sets"])},
            "camera": {"type": "string", "enum": list(kit["cameras"])},
            **visual_arrays,
            "source_ids": {"type": "array", "items": {"type": "integer"}},
        },
        "required": ["id", "narration", "narration_en", "on_screen_text", "big_number", "action", "set", "camera",
                     "fx", "props", "source_ids"],
        "additionalProperties": False,
    }
    source = {
        "type": "object",
        "properties": {
            "id": {"type": "integer"},
            "title": {"type": "string"},
            "url": {"type": "string"},
            "note": {"type": "string"},
        },
        "required": ["id", "title", "url", "note"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "topic": {"type": "string"},
            "title": {"type": "string"},
            "title_formula": {"type": "string", "enum": formula_ids},
            "slug": {"type": "string"},
            "hook_text": {"type": "string"},
            "description": {"type": "string"},
            "hashtags": {"type": "array", "items": {"type": "string"}},
            "scenes": {"type": "array", "items": scene},
            "sources": {"type": "array", "items": source},
        },
        "required": ["topic", "title", "title_formula", "slug", "hook_text", "description", "hashtags", "scenes", "sources"],
        "additionalProperties": False,
    }


# ---------------------------------------------------------------- prompt
def rules_text(cfg: dict, kit: dict) -> str:
    """The channel's writing rules — shared by the API backend and CLAUDE.md."""
    info = usage(cfg)
    formulas = "\n".join(
        f"- {f['id']}: {f['en']} / {f['th']}" + ("  (ห้ามใช้รอบนี้ — เต็มโควตา)" if f["id"] in info["blocked"] else "")
        for f in load_formulas()
    )
    actions = ", ".join(a for a in kit["actions"] if a != "serious_stare")
    return f"""ช่อง YouTube Shorts ภาษาไทยชื่อ "{cfg['name']}"
แนวช่อง: {cfg['concept']}
ความยาวเป้าหมาย {cfg['duration_target_sec']} วินาที (30–60), แนวตั้ง 9:16, มีพิธีกรตัวละครบล็อก 3D

กฎการเขียนบท:
1. ภาษาไทยทั้งหมด น้ำเสียงจริงจังเหมือนสารคดี ทั้งที่คำถามไร้สาระ
2. ฉากแรก (3 วินาทีแรก) ต้องเปิดด้วยคำถามหรือข้อเท็จจริงที่แปลก เป็น hook
3. 5–9 ฉาก ฉากละ 1–2 ประโยคสั้น พูดจบในประมาณ 3–6 วินาที
4. ตัวเลขใน narration เขียนเป็นคำอ่านเสมอ เช่น "เก้าสิบมิลลิลิตร" ห้ามมีตัวเลขอารบิกหรือเลขไทย — ตัวเลขจริงใส่ใน big_number
5. ชื่อภาษาอังกฤษใน narration เขียนเป็นคำอ่านไทย
6. ทุกตัวเลขและข้อเท็จจริงต้องมาจากแหล่งที่ค้นได้จริง ใส่ใน sources และอ้างด้วย source_ids ในฉาก ห้ามแต่ง ถ้าเป็นการคำนวณเอง ให้บอกใน note ของแหล่งว่าคำนวณจากอะไร
7. ควรมีหักมุมหรือข้อเท็จจริงที่คาดไม่ถึง 1 อย่างก่อนจบ
8. ห้ามใส่ประโยคปิดท้าย "{cfg['outro']}" ในฉาก — ระบบเติมให้เอง
9. ห้ามทำเนื้อหาที่คนดูเอาไปลองแล้วอันตราย
10. action เลือกจาก: {actions}
    set เลือกจาก: {', '.join(kit['sets'])}
    camera เลือกจาก: {', '.join(kit['cameras'])}
    fx เลือกจาก: {', '.join(kit.get('fx', {})) or 'ไม่มีในชุดฉาก'} (ใช้ [] ได้)
    props เลือกจาก: {', '.join(kit.get('props', {})) or 'ไม่มีในชุดฉาก'} (ใช้ [] ได้)
11. on_screen_text: ข้อความสั้นมากบนจอ (ไม่เกิน 18 ตัวอักษร) หรือ null; hook_text คือข้อความตัวใหญ่ 3 วินาทีแรก
12. slug: ภาษาอังกฤษตัวเล็กคั่นด้วย - ไม่เกิน 5 คำ
13. title_formula เลือกจากรายการนี้ (ห้ามใช้ตัวที่เต็มโควตา) แล้วเขียน title เป็นภาษาไทยตามโครงสูตร ด้วยน้ำเสียงช่อง ไม่ใช่แปลตรงตัว:
{formulas}
14. description 2–3 บรรทัด + บอกว่าข้อมูลมาจากไหน; hashtags 3–5 อัน มี #shorts
15. narration_en: คำแปลภาษาอังกฤษของ narration (เป็นซับบรรทัดล่าง) แปลให้เป็นธรรมชาติ สั้นกระชับ ใช้ตัวเลขอารบิกได้
    ใส่ , หรือ . หรือ ? ตรงที่บทไทยเว้นวรรค ให้ท่อนภาษาอังกฤษมีจำนวนเท่ากับท่อนภาษาไทย (ระบบจะโชว์ทีละท่อนตามเวลาที่พูดท่อนไทยนั้น)
16. ทุกฉากต้องทำให้เห็นสิ่งที่กำลังพูด เลือก set/action/camera/fx/props ให้ตรงกับบท เช่น ให้พิธีกรตดจริงในภาพ ใช้ภาพกว้างหรือมุมสูง ให้เห็นฝูงคนตดพร้อมกัน หรือพาไปดูโลกจากอวกาศ อย่าให้พิธีกรยืนพูดเฉย ๆ เกิน 2 ฉากติดกัน"""


# ---------------------------------------------------------------- api backend
def _text_of(message) -> str:
    return "".join(b.text for b in message.content if b.type == "text")


def _create(client, **kwargs):
    """messages.create with server-side refusal fallback, handling pause_turn for server tools."""
    messages = kwargs.pop("messages")
    while True:
        resp = client.beta.messages.create(
            betas=[MODEL_FALLBACK_BETA], fallbacks="default", messages=messages, **kwargs
        )
        if resp.stop_reason == "refusal":
            raise StageError(f"Claude ปฏิเสธคำขอ: {getattr(resp.stop_details, 'explanation', '')}")
        if resp.stop_reason == "pause_turn":
            messages = messages + [{"role": "assistant", "content": resp.content}]
            continue
        return resp


def generate_api(topic: str, cfg: dict, kit: dict) -> dict:
    import anthropic

    client = anthropic.Anthropic()
    model = cfg["script"]["model"]
    rules = rules_text(cfg, kit)

    log("  ค้นข้อมูลจริงด้วย web search ...")
    research = _create(
        client,
        model=model,
        max_tokens=16000,
        output_config={"effort": "medium"},
        tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": 8}],
        system=rules,
        messages=[{
            "role": "user",
            "content": f"หัวข้อคลิป: {topic}\n\nค้นหาข้อมูลและตัวเลขจริงที่ต้องใช้ตอบคำถามนี้อย่างจริงจัง "
                       "พร้อม URL ของแต่ละแหล่ง แสดงวิธีคำนวณถ้าต้องคำนวณเอง และหาหักมุม 1 อย่าง "
                       "ตอบเป็นโน้ตสั้นๆ เป็นข้อๆ",
        }],
    )
    notes = _text_of(research)

    log("  เขียนบทเป็น script.json ...")
    resp = _create(
        client,
        model=model,
        max_tokens=16000,
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": script_schema(kit)}},
        system=rules,
        messages=[{
            "role": "user",
            "content": f"หัวข้อคลิป: {topic}\n\nโน้ตข้อมูลที่ค้นมา:\n{notes}\n\n"
                       "เขียนบทคลิปตามกฎ ใช้เฉพาะตัวเลขที่มีในโน้ตและมี URL",
        }],
    )
    if resp.stop_reason == "max_tokens":
        raise StageError("บทยาวเกิน max_tokens")
    return json.loads(_text_of(resp))


# ---------------------------------------------------------------- finalize
def finalize(script: dict, cfg: dict) -> dict:
    """Number scenes, drop any outro Claude added anyway, append the fixed outro scene."""
    outro = cfg["outro"]
    scenes = [s for s in script["scenes"] if not s.get("is_outro") and s.get("narration", "").strip() != outro]
    for i, sc in enumerate(scenes, 1):
        sc["id"] = i
        sc.setdefault("on_screen_text", None)
        sc.setdefault("big_number", None)
        sc.setdefault("source_ids", [])
    last_set = scenes[-1]["set"] if scenes else "studio"
    # Keep the established outro set when a draft's final story shot changes.
    outro_set = next((s["set"] for s in script["scenes"] if s.get("is_outro") and s.get("set")), last_set)
    scenes.append({
        "id": len(scenes) + 1,
        "narration": outro,
        "narration_en": cfg.get("outro_en", ""),
        "on_screen_text": None,
        "big_number": None,
        "action": cfg["outro_action"],
        "set": outro_set,
        "camera": cfg["outro_camera"],
        "fx": [],
        "props": [],
        "source_ids": [],
        "is_outro": True,
    })
    script["scenes"] = scenes
    script["outro"] = outro
    return script


def run_stage(topic: str | None, clip_dir: Path | None, cfg: dict, backend: str = "auto") -> Path:
    kit = load_kit()
    if backend == "auto":
        backend = "api" if os.environ.get("ANTHROPIC_API_KEY") else "session"

    before = None
    if clip_dir and (clip_dir / "script.json").exists():
        before = (clip_dir / "script.json").read_text(encoding="utf-8")
        script = json.loads(before)
    elif backend == "api":
        if not topic:
            raise StageError("ต้องระบุหัวข้อ")
        script = generate_api(topic, cfg, kit)
        clip_dir = clip_dir or new_clip_dir(script.get("slug") or "clip")
    else:
        clip_dir = clip_dir or new_clip_dir("clip")
        save_json(clip_dir / "topic.json", {"topic": topic})
        raise WaitingForInput(
            f"ยังไม่มี script.json — ให้ Claude Code ค้นข้อมูลและเขียนบทตาม CLAUDE.md แล้วบันทึกที่\n"
            f"  {clip_dir / 'script.json'}\n"
            f"จากนั้นรันต่อ: python run.py --clip \"{clip_dir}\""
        )

    script = finalize(script, cfg)
    errors, warnings = lint.check(script, cfg, kit)
    for w in warnings:
        log(f"  เตือน: {w}")
    # only rewrite when something changed, so a re-run doesn't make the voice look stale
    if before is None or script != json.loads(before):
        save_json(clip_dir / "script.json", script)
    if errors:
        raise StageError("บทไม่ผ่านกฎ:\n  " + "\n  ".join(errors))
    log(f"  บท: {script['title']} ({len(script['scenes'])} ฉากรวมปิดท้าย)")
    return clip_dir
