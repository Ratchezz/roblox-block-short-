# รู้ไหมใครถาม — Auto Video Pipeline

> สเปกโปรเจกต์สำหรับให้ Claude Code สร้างระบบผลิตคลิปสั้นอัตโนมัติ
> วางไฟล์นี้ในโฟลเดอร์โปรเจกต์ (จะเปลี่ยนชื่อเป็น `CLAUDE.md` ก็ได้) แล้วสั่ง Claude Code: "อ่านไฟล์นี้แล้วสร้าง Phase 1"

---

## 1. เป้าหมาย

ผู้ใช้พิมพ์หัวข้อเดียว → ระบบผลิตคลิปแนวตั้ง 9:16 พร้อมโพสต์

```
หัวข้อ → สคริปต์ → เสียงพากย์ + timestamps → ภาพ 3D (Blender) → กราฟิก/ซับ (HyperFrames) → ประกอบ (ffmpeg) → โพสต์
```

---

## 2. แนวช่อง (Style Guide)

- **ชื่อช่อง:** รู้ไหมใครถาม
- **คอนเซปต์:** คำถามแปลก ไร้สาระ แต่ตอบอย่างจริงจังด้วยข้อมูลและตัวเลขจริง ให้คนดูรู้สึก "ดูทำไมเนี่ย"
- **ประเภทคลิป:** ความรู้ / แก้ปัญหา / "ถ้าหากว่า..."
- **ความยาว:** 30–60 วินาที
- **ภาษา:** ไทยก่อน (อังกฤษทีหลัง)
- **ภาพ:** 3D low-poly สีสด ตัวละครสไตล์ Roblox เป็นพิธีกรประจำช่อง
- **เสียง:** เสียงโคลนของเจ้าของช่อง (ElevenLabs)
- **ประโยคปิดท้าย (บังคับทุกคลิป):** "แชร์ความรู้นี้ไปให้เพื่อนของคุณ" พูดด้วยน้ำเสียงจริงจัง
- **Hook:** 3 วินาทีแรกต้องเปิดด้วยคำถามหรือข้อเท็จจริงที่แปลก

### สูตรชื่อคลิป (อ้างอิง TubeLab, พ.ย. 2026)

| สูตร | Outlier score |
|---|---|
| The Dark Side of [X] Explained — ด้านมืดของ [X] | 10.4x |
| Is [X] the New King of [Y]? — [X] คือราชาคนใหม่ของ [Y]? | 9.9x |
| The Hard Truth About [X] — ความจริงที่เจ็บปวดของ [X] | 9.6x |
| Why [X] Are the [Y] on Earth — ทำไม [X] ถึงเป็น [Y] ที่สุดในโลก | 9.4x |
| The Strangest [X] on Earth — [X] ที่แปลกที่สุดในโลก | 9.2x |
| What Really Happens Inside [X] — เกิดอะไรขึ้นจริงๆ ข้างใน [X] | 8.5x |
| Why [X] Took [Y] Years — ทำไม [X] ใช้เวลาตั้ง [Y] ปี | 7.9x |
| The True Story Behind [X] — เรื่องจริงเบื้องหลัง [X] | 7.5x |
| Why Everyone Is Leaving [X] — ทำไมทุกคนถึงหนีออกจาก [X] | 7.2x |
| Why Nobody Lives in [X] — ทำไมไม่มีใครอาศัยอยู่ที่ [X] | 7.2x |

กลไกร่วม: curiosity, question, open loop, controversy, secret

---

## 3. Tech Stack

| ส่วน | เครื่องมือ |
|---|---|
| สคริปต์ | Claude (`claude -p` แบบ headless หรือ Claude API) + web search หาข้อมูลจริง |
| เสียงพากย์ | ElevenLabs API — endpoint text-to-speech แบบ with-timestamps |
| ตัวละคร | อวาตาร์ Roblox → Blender ผ่าน RBX Toolbox (Gl2imm/RBX_Toolbox) |
| เรนเดอร์ 3D | Blender แบบ headless (`blender -b -P script.py`) บน PC ที่มีการ์ดจอแยก |
| กราฟิก/ซับ | HyperFrames (`npx skills add heygen-com/hyperframes`) |
| ประกอบคลิป | ffmpeg (concat + mix audio + burn subtitles) |
| โพสต์ | YouTube Data API (Shorts) / TikTok + IG ต้องขออนุมัติแอปก่อน |
| ภาษา | Python 3.11+ (orchestrator), Node.js (HyperFrames) |

---

## 4. โครงสร้างโฟลเดอร์

```
ruu-mai-krai-tham/
├── CLAUDE.md
├── .env                    # API keys (ห้าม commit)
├── run.py                  # จุดเริ่ม: python run.py "หัวข้อ"
├── pipeline/
│   ├── 01_script.py        # หัวข้อ → script.json
│   ├── 02_voice.py         # script.json → voice.mp3 + timings.json
│   ├── 03_render3d.py      # เรียก Blender เรนเดอร์แต่ละฉาก
│   ├── 04_graphics/        # โปรเจกต์ HyperFrames (ตัวหนังสือ, ตัวเลข, ซับ)
│   ├── 05_assemble.py      # ffmpeg รวมทุกอย่าง → final.mp4
│   └── 06_publish.py       # อัปโหลด
├── blender/
│   ├── host_character.blend   # ตัวละครหลัก rig แล้ว
│   ├── actions/               # ชุดท่าสำเร็จรูป
│   ├── sets/                  # ฉาก low-poly
│   └── render_scene.py
├── assets/
│   ├── music/
│   └── sfx/
└── output/
    └── 2026-12-03_<slug>/  # ไฟล์ทั้งหมดของแต่ละคลิป
```

---

## 5. รูปแบบ script.json

```json
{
  "topic": "ทำไมไม่มีใครอาศัยอยู่บนเกาะกลางวงเวียน",
  "title": "ทำไมไม่มีใครอาศัยอยู่บนเกาะกลางวงเวียน",
  "title_formula": "Why Nobody Lives in [X]",
  "duration_target_sec": 45,
  "sources": ["https://..."],
  "scenes": [
    {
      "id": 1,
      "narration": "เคยสงสัยไหม ทำไมเกาะกลางวงเวียนถึงไม่มีใครไปอยู่",
      "action": "point_at_camera",
      "set": "city_roundabout",
      "camera": "close_up",
      "on_screen_text": "ทำไมไม่มีใครอยู่?",
      "big_number": null
    },
    {
      "id": 2,
      "narration": "เกาะกลางวงเวียนขนาดเฉลี่ยกว้างประมาณสามสิบเมตร",
      "action": "thinking",
      "set": "city_roundabout",
      "camera": "wide",
      "on_screen_text": null,
      "big_number": { "value": 30, "unit": "เมตร" }
    }
  ],
  "outro": "แชร์ความรู้นี้ไปให้เพื่อนของคุณ"
}
```

### กฎการเขียนบท (สำหรับ Claude)

- ตัวเลขใน `narration` เขียนเป็นคำอ่าน เช่น "หนึ่งหมื่นสองพัน" (ตัวเลขจริงใส่ใน `big_number`)
- ชื่อภาษาอังกฤษเขียนเป็นคำอ่านไทยใน `narration`
- ทุกตัวเลข/ข้อเท็จจริงต้องมีแหล่งอ้างอิงใน `sources` ห้ามแต่ง
- `action` ต้องเลือกจากรายการท่าใน `blender/actions/` เท่านั้น
- ประโยคสั้น ฉากละ 1–2 ประโยค

---

## 6. ชุดท่าสำเร็จรูป (blender/actions/)

เริ่มที่ 15–20 ท่า:

`idle`, `talk`, `point_at_camera`, `point_side`, `shocked`, `thinking`, `shrug`, `facepalm`, `laugh`, `walk`, `run`, `jump`, `nod`, `shake_head`, `look_around`, `serious_stare` (ใช้ตอนปิดท้าย)

---

## 7. ตัวแปรใน .env

```
ANTHROPIC_API_KEY=
ELEVENLABS_API_KEY=
ELEVENLABS_VOICE_ID=        # voice_id ของเสียงที่โคลนไว้
BLENDER_PATH=
YOUTUBE_CLIENT_SECRET=
```

---

## 8. แผนการสร้าง (ทำทีละ Phase)

### Phase 1 — MVP (ไม่มี 3D)
หัวข้อ → script.json → เสียง + timings → HyperFrames ทำตัวหนังสือ/ตัวเลข/ซับบนพื้นสี → ffmpeg → `final.mp4`
**เสร็จเมื่อ:** `python run.py "หัวข้อ"` ได้คลิปดูได้ 1 ไฟล์

### Phase 2 — ตัวละคร 3D
ดึงอวาตาร์เข้า Blender, rig, ทำชุดท่า, สร้างฉาก 2–3 ฉาก, `render_scene.py` เรนเดอร์ตาม script.json แล้วซ้อนกราฟิกทับ

### Phase 3 — ขัดเกลา
ปากขยับตามเสียง (ใช้ timings), เพลงประกอบ, sound effects, ทรานสิชัน

### Phase 4 — โพสต์อัตโนมัติ
YouTube Shorts ก่อน → TikTok / IG Reels หลังแอปผ่านการอนุมัติ
ช่วงแรกให้ระบบหยุดรอกดยืนยันก่อนโพสต์

### Phase 5 — หาหัวข้อเอง + เรียนรู้
ดึงเทรนด์มาเสนอหัวข้อ, เก็บยอดวิว/คอมเมนต์มาใช้เลือกหัวข้อรอบถัดไป

---

## 9. เรื่องที่ต้องเช็กก่อนเริ่ม

- [ ] สมัคร ElevenLabs ตรง (ตอนนี้ใช้ผ่าน Magnific ซึ่งอาจไม่มี API) และโคลนเสียงให้ได้ voice_id
- [ ] เลือกตัวละครหลัก — ใช้อวาตาร์ของตัวเองหรือออกแบบเอง ไม่ใช้อวาตาร์คนอื่น
- [ ] ทดสอบเสียงภาษาไทยกับคำยาก/ตัวเลข
- [ ] เช็กนโยบาย YouTube เรื่องคอนเทนต์ซ้ำซากหรือผลิตจำนวนมาก ก่อนเปิดโพสต์อัตโนมัติเต็มรูปแบบ
