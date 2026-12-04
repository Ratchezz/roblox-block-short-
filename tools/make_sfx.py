"""Generate the original cartoon fart effects used by the Shorts pipeline."""
from __future__ import annotations

import argparse
import io
import math
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline.common import utf8_console  # noqa: E402

RATE = 48_000
PEAK = 10 ** (-3 / 20)


def fart(rng: np.random.Generator, duration: float, pitch: float, wobble: float, flutter: float) -> np.ndarray:
    t = np.arange(round(duration * RATE)) / RATE
    progress = t / duration
    jitter_times = np.arange(0, duration + 0.025, 0.025)
    jitter = np.interp(t, jitter_times, rng.normal(0, 0.025, len(jitter_times)))
    hz = pitch * (1.12 - 0.38 * progress + wobble * np.sin(2 * np.pi * (7 * t + 3 * t**2)) + jitter)
    phase = np.cumsum(hz) / RATE
    buzz = sum(np.sin(2 * np.pi * h * phase) / h**0.78 for h in range(1, 12))
    air = rng.standard_normal(len(t))
    raw = buzz * (0.82 + 0.17 * air) + (0.14 + 0.22 * (1 - progress)) * air

    hz_bin = np.fft.rfftfreq(len(t), 1 / RATE)
    formants = 0.24 + 1.15 * np.exp(-0.5 * ((hz_bin - 3 * pitch) / 150)**2)
    formants += 0.46 * np.exp(-0.5 * ((hz_bin - 740) / 260)**2)
    band = hz_bin / (hz_bin + 65) / (1 + (hz_bin / 2500)**4)
    filtered = np.fft.irfft(np.fft.rfft(raw) * formants * band, n=len(t))

    swell = np.minimum(t / 0.029, 1) ** 1.5
    decay = (1 - progress) ** 1.15
    pulses = 0.8 + 0.2 * np.sin(2 * np.pi * flutter * t + 0.7 * np.sin(2 * np.pi * 4 * t))
    return np.tanh(filtered * swell * decay * pulses * 1.55)


def crowd(rng: np.random.Generator) -> np.ndarray:
    stereo = np.zeros((round(2.5 * RATE), 2))
    # A few leaders followed by a denser, louder wave and its trailing voices.
    for i in range(48):
        at = 1.84 * (i / 47)**0.72 + rng.uniform(0, 0.07)
        burst = fart(rng, rng.uniform(0.29, 0.58), rng.uniform(63, 161),
                     rng.uniform(0.025, 0.12), rng.uniform(12, 33))
        pan = rng.uniform(-0.42, 0.42)
        angle = (1 + pan) * math.pi / 4
        start = round(at * RATE)
        gain = (0.26 + 0.74 * i / 47) * rng.uniform(0.54, 1.0)
        stereo[start:start + len(burst)] += gain * burst[:, None] * (math.cos(angle), math.sin(angle))
    return np.tanh(stereo.mean(axis=1) * 0.65)


def write_wav(path: Path, samples: np.ndarray) -> None:
    pcm = np.rint(samples * (PEAK * 32767 / np.max(np.abs(samples)))).astype('<i2')
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as wav:
        wav.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        wav.writeframes(pcm.tobytes())
    data = buffer.getvalue()
    if not path.is_file() or path.read_bytes() != data:
        path.write_bytes(data)
    print(path)


def main() -> None:
    utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ROOT / 'assets' / 'sfx')
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(20261203)
    variants = (
        (0.36, 157, 0.09, 32),  # short squeak
        (0.55, 106, 0.06, 21),  # classic
        (0.95, 121, 0.17, 17),  # long wobble
        (0.74, 66, 0.045, 13),  # low rumble
    )
    for i, settings in enumerate(variants, 1):
        write_wav(out / f'fart_{i}.wav', fart(rng, *settings))
    write_wav(out / 'fart_crowd.wav', crowd(rng))


if __name__ == '__main__':
    main()
