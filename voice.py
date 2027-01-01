"""Offline Chinese TTS. Caption boundaries follow the actual synthesized clauses."""

import json
import wave
from pathlib import Path

import numpy as np
import sherpa_onnx as so

from models import VOICE


def voice(lines, folder, sid=3):
    root = VOICE
    config = so.OfflineTtsConfig(
        model=so.OfflineTtsModelConfig(
            kokoro=so.OfflineTtsKokoroModelConfig(
                model=str(root / "model.int8.onnx"),
                voices=str(root / "voices.bin"),
                tokens=str(root / "tokens.txt"),
                data_dir=str(root / "espeak-ng-data"),
                lexicon=str(root / "lexicon-zh.txt")
                + ","
                + str(root / "lexicon-us-en.txt"),
            ),
            provider="cpu",
            num_threads=2,
            debug=False,
        )
    )
    if not config.validate():
        raise RuntimeError("Kokoro initialization failed")
    tts = so.OfflineTts(config)
    rate = tts.sample_rate
    chunks = [np.zeros(round(0.08 * rate))]
    captions = []
    for line in lines:
        a = tts.generate(line, sid=sid, speed=0.97)
        x = np.array(a.samples, dtype=np.float32)
        active = np.flatnonzero(abs(x) > 0.003)
        if len(active) < rate * 0.035:
            raise ValueError("missing speech")
        x = x[max(0, active[0] - round(rate * 0.045)) : active[-1] + round(rate * 0.09)]
        ramp = np.linspace(0, 1, min(240, len(x) // 2))
        x[: len(ramp)] *= ramp
        x[-len(ramp) :] *= ramp[::-1]
        start = sum(map(len, chunks)) / rate
        chunks.extend(
            [x, np.zeros(round(rate * (0.27 if line[-1] in "？。！" else 0.09)))]
        )
        captions.append([round(start, 3), round(start + len(x) / rate, 3), line])
    chunks.append(np.zeros(round(0.22 * rate)))
    y = np.concatenate(chunks)
    if not np.isfinite(y).all() or abs(y).max() < 0.01:
        raise ValueError("invalid signal")
    with wave.open(str(folder / "voice.wav"), "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", "NONE"))
        w.writeframes((y * (27500 / abs(y).max())).astype("<i2").tobytes())
    (folder / "timing.json").write_text(
        json.dumps(captions, ensure_ascii=False, indent=2)
    )
    print(
        "voice seconds",
        round(len(y) / rate, 2),
        "speaker",
        sid,
        "available",
        tts.num_speakers,
        flush=True,
    )
    return y, rate, captions


if __name__ == "__main__":
    d = Path("build")
    d.mkdir(exist_ok=True)
    voice(["你刚才眨眼了吧？", "好，轮到我了。"], d)
