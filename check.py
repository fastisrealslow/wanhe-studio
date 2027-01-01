import json
import re
import subprocess

import cv2
import numpy as np

from models import sha


def require(value, code):
    if not value:
        raise ValueError(code)


def stability(series):
    x = np.asarray(series, dtype=np.float32)
    delta = np.abs(np.diff(x, axis=0))
    luma = float(np.max(np.abs(np.diff(x.mean(axis=(1, 2))))))
    jump = float(delta.mean(axis=(1, 2)).max())
    wall = float(delta[:, :, :13].mean(axis=(1, 2)).max())
    require(
        luma < 3.5 and jump < 10 and wall < 7, "flicker, camera jump or unstable edge"
    )
    return dict(
        max_luma_step=round(luma, 3),
        max_frame_delta=round(jump, 3),
        max_left_edge_delta=round(wall, 3),
    )


def inspect(folder):
    path = folder / "video.mp4"
    info = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_format",
                "-show_streams",
                "-of",
                "json",
                path,
            ]
        )
    )
    video, audio = info["streams"]
    require(
        (video["width"], video["height"], video["codec_name"], video["pix_fmt"])
        == (1080, 1920, "h264", "yuv420p"),
        "unexpected format",
    )
    require(
        audio["codec_name"] == "aac" and int(audio["sample_rate"]) == 48000,
        "audio format",
    )
    duration = float(video["duration"])
    require(
        6 <= duration <= 40 and abs(duration - float(audio["duration"])) < 0.14,
        "av duration",
    )
    require("AI" in info["format"]["tags"]["comment"], "metadata")
    c = json.loads((folder / "timing.json").read_text())
    last = 0
    for start, end, line in c:
        require(
            last <= start + 1e-5 < end < duration and end - start >= 0.235,
            "caption timing",
        )
        last = end
    require(duration - last >= 0.20, "voice cut at end")
    cover = cv2.imread(str(folder / "cover.jpg"))
    require(cover is not None and cover.shape[:2] == (720, 1280), "cover")
    run = subprocess.run(
        [
            "ffmpeg",
            "-nostats",
            "-hide_banner",
            "-i",
            path,
            "-af",
            "ebur128=peak=true",
            "-vf",
            "blackdetect=d=0.25:pix_th=0.04,freezedetect=n=-50dB:d=1.25",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        check=True,
        text=True,
    )
    log = run.stderr
    require("freeze_start:" not in log and "black_start:" not in log, "frozen or black")
    loud = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", log)[-1])
    peak = float(re.findall(r"Peak:\s+(-?[\d.]+) dBFS", log)[-1])
    require(-20 < loud < -12 and peak < -0.3, "loudness")
    cap = cv2.VideoCapture(str(path))
    n = 0
    frames = []
    series = []
    while cap.grab():
        ok, im = cap.retrieve()
        require(ok, "decode")
        scaled = cv2.resize(im, (180, 320), interpolation=cv2.INTER_AREA)
        series.append(cv2.cvtColor(scaled, cv2.COLOR_BGR2GRAY)[28:197])
        if n % 6 == 0:
            frames.append(
                cv2.resize(
                    im[430:880, 160:920], (96, 56), interpolation=cv2.INTER_AREA
                ).astype(float)
            )
        n += 1
    cap.release()
    require(n == int(video["nb_frames"]), "frame mismatch")
    motion = np.mean(np.abs(np.diff(frames, axis=0)), axis=(1, 2, 3))
    require(np.median(motion) > 0.7 and np.max(motion) < 75, "motion")
    result = dict(
        **stability(series),
        seconds=round(duration, 3),
        frames=n,
        format="1080x1920 H.264 / AAC 48k",
        lufs=loud,
        peak_dbtp=peak,
        motion=round(float(np.median(motion)), 2),
        captions=len(c),
        video_sha256=sha(path),
        cover_sha256=sha(folder / "cover.jpg"),
    )
    (folder / "qa.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result), flush=True)
    return result
