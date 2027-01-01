"""Import approved vertical phone videos into a new private take folder, offline."""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from check import require
from models import sha


def probe(file):
    return json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_format",
                "-show_streams",
                "-of",
                "json",
                file,
            ]
        )
    )


def prepare(source, destination, kind):
    source = source.resolve(strict=True)
    destination = destination.resolve()
    require(kind in {"camera", "virtual"}, "declare the type of footage")
    require(
        not destination.exists() and not destination.is_relative_to(source),
        "choose a fresh destination",
    )
    files = [
        p
        for p in sorted(source.iterdir())
        if p.is_file()
        and not p.is_symlink()
        and p.suffix.lower() in (".mov", ".mp4", ".m4v")
    ]
    require(files, "no clips")
    destination.parent.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=destination.parent))
    records = []
    try:
        for i, file in enumerate(files):
            data = probe(file)
            stream = next(v for v in data["streams"] if v["codec_type"] == "video")
            w, h = stream["width"], stream["height"]
            rotation = next(
                (
                    int(r["rotation"])
                    for r in stream.get("side_data_list", [])
                    if "rotation" in r
                ),
                0,
            )
            if rotation % 180:
                w, h = h, w
            require(w < h and w / h >= 0.5 and w / h <= 0.67, "use vertical 9:16")
            require(
                stream.get("color_transfer") not in ("smpte2084", "arib-std-b67"),
                "use SDR camera mode",
            )
            require(
                2.5 <= float(data["format"]["duration"]) <= 60,
                "use clips of 2.5–60 seconds",
            )
            dst = folder / f"shot-{i + 1:03}.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-i",
                    file,
                    "-map",
                    "0:v:0",
                    "-an",
                    "-sn",
                    "-dn",
                    "-map_metadata",
                    "-1",
                    "-map_chapters",
                    "-1",
                    "-vf",
                    "fps=24,scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920,setsar=1,format=yuv420p",
                    "-threads",
                    "3",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "15",
                    "-movflags",
                    "+faststart",
                    dst,
                ],
                check=True,
            )
            info = probe(dst)
            require(
                len(info["streams"]) == 1
                and info["streams"][0]["codec_type"] == "video",
                "expected silent clip",
            )
            digest = sha(dst)
            require(
                not any(r["sha256"] == digest for r in records), "duplicate footage"
            )
            records.append(
                dict(
                    file=dst.name,
                    frames=int(info["streams"][0]["nb_frames"]),
                    kind=kind,
                    sha256=digest,
                )
            )
        (folder / "index.json").write_text(json.dumps(records, indent=2))
        os.rename(folder, destination)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return records


if __name__ == "__main__":
    os.umask(0o077)
    ap = argparse.ArgumentParser()
    ap.add_argument("source", type=Path)
    ap.add_argument("destination", type=Path)
    ap.add_argument("--kind", choices=["camera", "virtual"], required=True)
    args = ap.parse_args()
    print(
        "Prepared",
        len(prepare(args.source, args.destination, args.kind)),
        "silent shots",
    )
