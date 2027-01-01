"""Optional portable, pre-auditioned takes; no private content in this repository."""

import json
import re
import subprocess
import wave

import numpy as np

from check import require
from models import sha


def clips(root):
    rows = []
    for line in (root / "config/season01.txt").read_text().splitlines():
        key, cat, title, raw = line.split("|")
        require(re.fullmatch("[0-9]{3}", key), "invalid clip id")
        rows.append(
            dict(
                id=key,
                title=title,
                cat=cat,
                lines=raw.split("/"),
                crop=[20, 78, 680],
                speaker=3,
                phase=int(key) % 9 * 0.41,
            )
        )
    require(
        len({x["id"] for x in rows}) == len(rows) == len({x["title"] for x in rows}),
        "duplicate inventory",
    )
    return rows


def load(root, item, folder):
    raw = root / "media/audio" / (item["id"] + ".flac")
    meta = json.loads(raw.with_suffix(".json").read_text())
    require(meta["sha256"] == sha(raw) and meta["accuracy"] >= 0.95, "unaudited speech")
    words = meta["words"]
    cursor = 0
    cues = []
    for s in item["lines"]:
        text = "".join(re.findall("[一-鿿]", s))
        part = words[cursor : cursor + len(text)]
        require(text == "".join(w[0] for w in part), "speech content changed")
        start = part[0][1] + 0.04
        end = part[-1][2] + 0.04
        cues.append([start, end, s])
        cursor += len(text)
    require(len(words) == cursor, "unconsumed words")
    for i, (a, b, s) in enumerate(cues[:-1]):
        cues[i][1] = min(b, cues[i + 1][0])
    audio = folder / "voice.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-i",
            str(raw),
            "-af",
            "adelay=40,apad=pad_dur=0.5",
            "-ar",
            "24000",
            "-ac",
            "1",
            str(audio),
        ],
        check=True,
    )
    with wave.open(str(audio)) as src:
        y = (
            np.frombuffer(src.readframes(src.getnframes()), dtype="<i2").astype(
                np.float32
            )
            / 32768.0
        )
    (folder / "timing.json").write_text(json.dumps(cues, ensure_ascii=False))
    return y, 24000, cues
