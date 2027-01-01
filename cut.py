"""Fixed framing by default. Optional sentence-aware jump cuts. Keep a continuous voice track and native motion."""

import itertools
import json
import os
import random
import shutil
import subprocess
from pathlib import Path

import cv2

from check import inspect, require
from models import sha
from render import titles, validate
from voice import voice

FPS = 24


def plan(length, cues, sources, seed):
    # Cuts may lead the next sentence by a few frames. Never repeat a shot.
    rng = random.Random(seed)
    sources = list(sources)
    rng.shuffle(sources)
    edges = [
        round(max((a[1] + b[0]) / 2, b[0] - 0.16) * FPS) for a, b in zip(cues, cues[1:])
    ]
    best = None
    for n in range(3, min(6, len(sources), len(edges) + 1) + 1):
        for mid in itertools.combinations(edges, n - 1):
            pts = [0, *mid, length]
            spans = [b - a for a, b in zip(pts, pts[1:])]
            if min(spans) < 24:
                continue
            remaining = sources.copy()
            shots = [None] * n
            for j in sorted(range(n), key=lambda z: -spans[z]):
                src = next(
                    (x for x in remaining if x["frames"] >= spans[j] * 0.87), None
                )
                if src is None:
                    break
                shots[j] = src
                remaining.remove(src)
            else:
                cost = sum((w / FPS - 2.55) ** 2 for w in spans) + rng.random() * 0.12
                if best is None or best[0] > cost:
                    best = (cost, shots, spans)
    require(best is not None, "need new motion takes for these beats")
    _, shots, spans = best
    result = []
    for j, (src, w) in enumerate(zip(shots, spans)):
        frames = min(w, src["frames"])
        start = rng.randint(0, src["frames"] - frames)
        result.append(
            dict(
                file=src["file"],
                start=start,
                frames=frames,
                out=w,
                zoom=[1.07, 1, 1.125, 1.025, 1.1, 1][j],
            )
        )
    return result


def continuous(length, sources, seed):
    """Prefer one full take. Contiguous shards may be joined only by explicit take ID."""
    groups = {}
    for src in sources:
        groups.setdefault(src.get("take", src["file"]), []).append(src)
    options = [
        rows for rows in groups.values() if sum(a["frames"] for a in rows) >= length
    ]
    require(options, "no uninterrupted take long enough")
    rng = random.Random(seed)
    parts = rng.choice(options)
    start = rng.randint(0, sum(a["frames"] for a in parts) - length)
    result = []
    for src in parts:
        count = src["frames"]
        if start >= count:
            start -= count
            continue
        frames = min(length, count - start)
        result.append(
            dict(file=src["file"], start=start, frames=frames, out=frames, zoom=1)
        )
        length -= frames
        if not length:
            break
        start = 0
    return result


def edit(item, folder, media, reader=None):
    validate(item)
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    fonts = folder / "fonts"
    fonts.mkdir(exist_ok=True)
    if os.getenv("WANHE_FONT"):
        shutil.copy2(os.environ["WANHE_FONT"], fonts)
    if reader:
        y, sr, cues = reader(item, folder)
    else:
        y, sr, cues = voice(item["lines"], folder, item["speaker"])
    duration = len(y) / sr
    length = round(duration * FPS)
    sources = json.loads((media / "index.json").read_text())
    kinds = {s.get("kind", "virtual") for s in sources}
    require(kinds in ({"camera"}, {"virtual"}), "do not mix source types")
    camera = kinds == {"camera"}
    titles(folder, cues, duration, camera=camera)
    checked = {}
    for src in sources:
        path = (media / src["file"]).resolve()
        require(
            path.parent == media.resolve() and sha(path) == src["sha256"],
            "invalid source",
        )
        checked[src["file"]] = src["frames"]
    key = item.get("id", "test")
    special = media / (key + ".json")
    cuts = (
        json.loads(special.read_text())
        if special.exists()
        else continuous(length, sources, key)
    )
    require(
        sum(r["out"] for r in cuts) == length
        and len({r["file"] for r in cuts}) == len(cuts),
        "bad cut timing",
    )
    (folder / "cuts.json").write_text(json.dumps(cuts, indent=2))
    cmd = ["ffmpeg", "-v", "error", "-y", "-filter_complex_threads", "2"]
    filters = []
    for i, r in enumerate(cuts):
        file = r["file"]
        start, frames, out = r["start"], r["frames"], r["out"]
        require(
            0 <= start < start + frames <= checked[file]
            and 0.85 <= frames / out <= 1.1,
            "unsuitable cut",
        )
        cmd.extend(["-i", str((media / file).resolve())])
        w = 2 * round(540 * r["zoom"])
        filters.append(
            f"[{i}:v]trim=start_frame={start}:end_frame={start + frames},settb=AVTB,setpts=N*{out}/({frames}*24*TB),fps=24:round=near,tpad=stop_mode=clone:stop=2,trim=end_frame={out},scale={w}:{round(w * 16 / 9)}:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920,setsar=1,format=yuv420p[v{i}]"
        )
    n = len(cuts)
    filters.append(
        "".join(f"[v{i}]" for i in range(n))
        + f"concat=n={n}:v=1:a=0,ass=sub.ass:fontsdir=fonts,format=yuv420p[v]"
    )
    filters.append(
        f"[{n}:a]highpass=f=76,equalizer=f=3600:t=q:w=1:g=-1.8,aecho=0.93:0.9:19|33|47:0.044|0.028|0.017,loudnorm=I=-16:TP=-2:LRA=9,aresample=48000,atrim=duration={duration}[a]"
    )
    cmd.extend(
        [
            "-i",
            "voice.wav",
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-r",
            "24",
            "-c:v",
            "libx264",
            "-threads",
            "3",
            "-preset",
            "veryfast",
            "-crf",
            "16",
            "-c:a",
            "aac",
            "-b:a",
            "144k",
            "-metadata",
            "comment=AI synthetic narration, original camera footage"
            if camera
            else "comment=AI generated fictional adult presenter and synthetic voice",
            "-movflags",
            "+faststart",
            "video.mp4",
        ]
    )
    subprocess.run(cmd, check=True, cwd=folder)
    cap = cv2.VideoCapture(str(folder / "video.mp4"))
    cap.set(1, 8)
    ok, frame = cap.read()
    cap.release()
    require(ok, "missing cover frame")
    cv2.imwrite(
        str(folder / "cover.jpg"),
        cv2.resize(frame[326:934], (1280, 720), interpolation=cv2.INTER_LANCZOS4),
        [1, 95],
    )
    result = inspect(folder)
    item["camera"] = camera
    (folder / "preview.json").write_text(
        json.dumps(
            dict(
                title=item["title"],
                submitted=False,
                creation_statement=dict(id=1),
                media=result,
            ),
            ensure_ascii=False,
            indent=2,
        )
    )
    return result


if __name__ == "__main__":
    edit(
        json.loads(Path("sample.json").read_text()), Path("build"), Path("assets/takes")
    )
