"""Shared helpers: paths, config, .env, ffmpeg wrappers, Thai text utils."""
from __future__ import annotations

import json
import os
import re
import subprocess
import unicodedata
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
OUTPUT_DIR = ROOT / "output"
ASSETS_DIR = ROOT / "assets"

AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac")
DIGITS_RE = re.compile(r"[0-9๐-๙]")  # ASCII + Thai digits


class StageError(Exception):
    """A stage failed and the run must stop."""


class WaitingForInput(Exception):
    """A stage needs something from a human (e.g. the voice file from Magnific)."""


# ---------------------------------------------------------------- io / config
def load_json(path: Path | str):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_json(path: Path | str, data) -> None:
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_config() -> dict:
    return load_json(CONFIG_DIR / "channel.json")


def load_kit() -> dict:
    return load_json(CONFIG_DIR / "scene_kit.json")


def load_env() -> None:
    """Minimal .env loader. Real environment variables win over the file."""
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.split(" #", 1)[0].strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


def log(msg: str) -> None:
    print(msg, flush=True)


def utf8_console() -> None:
    """Thai text breaks on Windows consoles that default to cp874/cp1252."""
    import sys

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


# ---------------------------------------------------------------- clip folders
def slugify(text: str, fallback: str = "clip") -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:48].strip("-") or fallback


def new_clip_dir(slug: str) -> Path:
    OUTPUT_DIR.mkdir(exist_ok=True)
    base = f"{date.today().isoformat()}_{slugify(slug)}"
    path = OUTPUT_DIR / base
    n = 2
    while path.exists():
        path = OUTPUT_DIR / f"{base}-{n}"
        n += 1
    path.mkdir(parents=True)
    return path


def find_audio(folder: Path, stem: str) -> Path | None:
    for ext in AUDIO_EXTS:
        p = folder / f"{stem}{ext}"
        if p.exists() and p.stat().st_size > 0:
            return p
    return None


# ---------------------------------------------------------------- subprocess
def run(cmd: list, cwd: Path | None = None) -> str:
    proc = subprocess.run(
        [str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout)[-3000:]
        raise StageError(f"command failed ({proc.returncode}): {' '.join(map(str, cmd[:6]))} ...\n{tail}")
    return proc.stdout


def ffprobe_duration(path: Path) -> float:
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", path])
    return float(out.strip())


def to_wav(src: Path, dst: Path, sample_rate: int = 48000) -> Path:
    run(["ffmpeg", "-y", "-v", "error", "-i", src, "-ac", "1", "-ar", sample_rate, "-c:a", "pcm_s16le", dst])
    return dst


# ---------------------------------------------------------------- Thai text
def visible_len(text: str) -> int:
    """Length as it looks on screen: Thai above/below marks don't take width."""
    return sum(1 for ch in text if not ch.isspace() and unicodedata.category(ch) not in ("Mn", "Me", "Cf"))


def thai_words(text: str) -> list[str]:
    """Split Thai text into words (keeps spaces out)."""
    from pythainlp.tokenize import word_tokenize

    return [w for w in word_tokenize(text, engine="newmm", keep_whitespace=False) if w.strip()]


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    c = color.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
