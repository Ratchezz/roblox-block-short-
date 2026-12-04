"""Title-formula rotation (TubeLab: one title shape on >half of a channel = repetitive-content red flag).

    python -m pipeline.titles      # show how often each formula was used lately
"""
from __future__ import annotations

from collections import Counter

from .common import CONFIG_DIR, OUTPUT_DIR, load_config, load_json, utf8_console


def load_formulas() -> list[dict]:
    return load_json(CONFIG_DIR / "title_formulas.json")["formulas"]


def recent_formulas(window: int) -> list[str]:
    """title_formula of the most recent clips (newest first)."""
    scripts = sorted(OUTPUT_DIR.glob("*/script.json"), key=lambda p: p.parent.name, reverse=True)
    used = []
    for path in scripts[:window]:
        try:
            used.append(load_json(path).get("title_formula") or "question")
        except (OSError, ValueError):
            continue
    return used


def usage(cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    window = cfg["script"]["history_window"]
    cap = cfg["script"]["max_title_formula_share"]
    used = recent_formulas(window)
    counts = Counter(used)
    total = len(used)
    shares = {f["id"]: (counts.get(f["id"], 0) / total if total else 0.0) for f in load_formulas()}
    # With few clips any single use is a big share; only block once there is some history.
    blocked = [fid for fid, share in shares.items() if total >= 5 and share >= cap]
    return {"total": total, "shares": shares, "blocked": blocked, "cap": cap}


def main() -> None:
    utf8_console()
    info = usage()
    print(f"คลิปล่าสุด {info['total']} คลิป · เพดานต่อสูตร {info['cap']:.0%}")
    for f in load_formulas():
        share = info["shares"][f["id"]]
        flag = "  ← เต็มโควตา ห้ามใช้" if f["id"] in info["blocked"] else ""
        print(f"  {f['id']:<17} {share:5.0%}  {f['th']}{flag}")


if __name__ == "__main__":
    main()
