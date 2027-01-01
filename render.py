"""Clean-room CPU rendering integration test and offline renderer."""

import json
import math
import os
import re
import subprocess
import time
from pathlib import Path

import cv2
import numpy as np

from animate import Actor
from check import inspect, require
from voice import voice


def validate(item):
    text = item["title"] + "".join(item["lines"])
    require(
        3 <= len(item["title"]) <= 60 and 4 <= len(item["lines"]) <= 18, "structure"
    )
    require(
        all(
            1 <= len(s) <= 13 and re.fullmatch(r"[一-鿿，。？！、…]+", s)
            for s in item["lines"]
        ),
        "unsupported caption",
    )
    require(
        not re.search(
            r"(?i)app|软件|下载|扫码|加群|课[程堂]|私信|微信|链接|打赏|营销|训练营|付费|未成年|高中|青少年|羞辱|肾虚|治[疗愈]|自残|自杀|激素|百分之百|保证有效|http|[<>{}@]",
            text,
        ),
        "topic or promotion",
    )
    require(0 <= item["speaker"] < 103, "invalid speaker")


def tc(t):
    v = round(100 * t)
    return "0:00:%02d.%02d" % (v // 100, v % 100)


def titles(folder, cues, duration, camera=False):
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Speech,Noto Sans CJK SC,92,&H00FFFFFF,&H00FFFFFF,&H00151312,&H75000000,-1,0,0,0,100,100,1,0,1,5,2,5,30,30,0,1
Style: Label,Noto Sans CJK SC,45,&H12FFFFFF,&H00FFFFFF,&H63302420,&H80000000,-1,0,0,0,100,100,1,0,1,2,1,9,36,40,75,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    disclosure = "AI 配音" if camera else "AI 生成 · 虚拟人物"
    s = header + f"Dialogue: 0,0:00:00.00,{tc(duration)},Label,,0,0,0,,{disclosure}\n"
    sub = ""
    for j, (a, b, text) in enumerate(cues):
        text = text.rstrip("，。")
        text = re.sub(
            "(一个小时|回来了|第二遍|手机|闹钟|只看一眼|眼睛|晚安|十秒钟|自己|又回来|这一条)",
            lambda m: r"{\c&H64DEFF&}" + m.group() + r"{\c&HFFFFFF&}",
            text,
            count=1,
        )
        end = min(cues[j + 1][0] - 0.015 if j + 1 < len(cues) else duration, b + 0.31)
        s += (
            f"Dialogue: 1,{tc(max(0, a - 0.02))},{tc(end)},Speech,,0,0,0,,"
            + r"{\pos(522,1318)}"
            + text
            + "\n"
        )
        fmt = lambda t: (
            "00:00:%02d,%03d" % (round(t * 1000) // 1000, round(t * 1000) % 1000)
        )
        sub += f"{j + 1}\n{fmt(a)} --> {fmt(end)}\n{cues[j][2]}\n\n"
    (folder / "sub.ass").write_text(s)
    (folder / "sub.srt").write_text(sub)


def perform(actor, folder, y, sr, cues, phase, fps):
    duration = len(y) / sr
    require(6 <= duration <= 39, "duration")
    titles(folder, cues, duration)
    h, w = actor.frame.shape[:2]
    os.environ.pop("WANHE_BILI", None)
    vf = "scale=1080:1920:flags=lanczos,unsharp=5:5:0.45,ass=sub.ass:fontsdir=fonts,format=yuv420p"
    cmd = [
        "ffmpeg",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{w}x{h}",
        "-r",
        "24",
        "-i",
        "-",
        "-i",
        "voice.wav",
        "-map",
        "0:v",
        "-map",
        "1:a",
        "-vf",
        vf,
        "-af",
        "highpass=f=62,loudnorm=I=-16:TP=-2:LRA=9,aresample=48000",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-c:v",
        "libx264",
        "-threads",
        "3",
        "-crf",
        "17",
        "-preset",
        "veryfast",
        "-metadata",
        "comment=AI generated virtual presenter and synthetic speech",
        "-movflags",
        "+faststart",
        "video.mp4",
    ]
    n = math.ceil(duration * fps)
    prev = None
    begin = time.monotonic()
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, cwd=folder) as enc:
        for i in range(n):
            t = i / fps
            vol = min(1, float(np.std(y[int(t * sr) : int((t + 0.06) * sr)])) * 11)
            current = actor.frame_at(t, vol, [c[0] for c in cues], phase)
            if prev is not None and fps == 12:
                enc.stdin.write(intermediate(prev, current).tobytes())
            enc.stdin.write(current.tobytes())
            prev = current
            if i == 0:
                c = current[238:643, :]
                cv2.imwrite(
                    str(folder / "cover.jpg"),
                    cv2.resize(c, (1280, 720), interpolation=cv2.INTER_LANCZOS4),
                    [1, 94],
                )
            if i % 24 == 0:
                print(
                    "neural frames",
                    i + 1,
                    n,
                    "elapsed",
                    round(time.monotonic() - begin, 1),
                    flush=True,
                )
        if fps == 12:
            enc.stdin.write(prev.tobytes())
        enc.stdin.close()
        require(enc.wait() == 0, "encode failed")


def intermediate(a, b):
    # Optical midpoint between two independently decoded 3D frames.
    h, w = a.shape[:2]
    small = [
        cv2.cvtColor(cv2.resize(x, (w // 2, h // 2)), cv2.COLOR_BGR2GRAY)
        for x in (a, b)
    ]
    flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
    field = cv2.resize(flow.calc(*small, None), (w, h))
    yy, xx = np.mgrid[:h, :w].astype("float32")
    warp = lambda x, d: cv2.remap(
        x,
        xx + d * field[:, :, 0],
        yy + d * field[:, :, 1],
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REFLECT_101,
    )
    return cv2.addWeighted(warp(a, -1), 0.5, warp(b, 1), 0.5, 0)


def render(item, folder, image, bank=None, fps=12):
    validate(item)
    cv2.setNumThreads(1)
    folder.mkdir(exist_ok=True, parents=True)
    (folder / "fonts").mkdir(exist_ok=True)
    if os.getenv("WANHE_FONT"):
        import shutil

        shutil.copy2(os.environ["WANHE_FONT"], folder / "fonts")
    if bank is None:
        y, sr, cues = voice(item["lines"], folder, item["speaker"])
    else:
        y, sr, cues = bank(item, folder)
    print("generating motion", flush=True)
    actor = Actor(image, item["crop"])
    perform(actor, folder, y, sr, cues, item.get("phase", 0), fps)
    result = inspect(folder)
    receipt = {
        "status": "simulated",
        "submitted": False,
        "title": item["title"],
        "creation_statement": {"id": 1},
        "media": result,
    }
    (folder / "preview.json").write_text(
        json.dumps(receipt, indent=2, ensure_ascii=False)
    )
    return result


if __name__ == "__main__":
    render(
        json.loads(Path("sample.json").read_text()),
        Path("build"),
        Path("assets/fixture.jpg"),
    )
