"""Relative 3D expression transfer between original or licensed adult performances."""

import argparse
import subprocess
from pathlib import Path

import cv2
import numpy as np

from animate import Actor, degrees, network
from render import intermediate


def extract(clip, box):
    cap = cv2.VideoCapture(str(clip))
    if not cap.isOpened():
        raise ValueError("unreadable driving video")
    rate = cap.get(cv2.CAP_PROP_FPS)
    if not 12 <= rate <= 120:
        raise ValueError("unexpected frame rate")
    x, y, n = box
    if min(x, y) < 0 or n < 128:
        raise ValueError("invalid crop")
    model = network("motion_extractor")
    poses = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        if len(poses) >= rate * 40:
            raise ValueError("limit each source to 40 seconds")
        region = f[y : y + n, x : x + n]
        if region.shape[:2] != (n, n):
            raise ValueError("crop outside frame")
        v = cv2.resize(region, (256, 256), interpolation=cv2.INTER_AREA)
        img = v[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255.0
        pitch, yaw, roll, t, e, s, k = model(img)
        angles = np.array(list(map(degrees, [pitch, yaw, roll])))
        poses.append(np.concatenate([angles, t.ravel()[:2], s.ravel(), e.ravel()]))
    cap.release()
    return np.array(poses), rate


def smooth(poses, rate):
    if (
        not np.isfinite(poses).all()
        or poses.ndim != 2
        or poses.shape[1] != 69
        or len(poses) < rate
    ):
        raise ValueError("invalid motion")

    def average(q, sigma):
        return cv2.GaussianBlur(
            q, (1, 0), sigmaX=0, sigmaY=sigma * rate, borderType=cv2.BORDER_REPLICATE
        )

    slow = average(poses, 0.065)
    detail = average(poses[:, 6:], 0.029)
    slow[:, 6:] = detail
    return slow - slow[: max(1, round(rate * 0.12))].mean(axis=0)


def drive(actor, delta):
    pitch, yaw, roll = np.clip(delta[:3], [-7, -8, -6], [7, 8, 6])
    kp = actor.pose(pitch * 0.86, yaw * 0.92, roll * 0.82)
    kp[:, :, :2] += np.clip(delta[3:5], -0.025, 0.025) * 0.66
    expr = np.clip(delta[6:].reshape(1, 21, 3), -0.033, 0.033)
    kp += actor.scale.reshape(1, 1, 1) * expr * 0.94
    return actor.decode(kp)


def transfer(track, rate, portrait, crop, dest):
    motion = smooth(track, rate)
    actor = Actor(portrait, crop)
    h, w = actor.frame.shape[:2]
    num = round(len(motion) * 24 / rate)
    positions = np.arange(0, num, 2)
    temporary = dest.with_suffix(".rendering.mp4")
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-s",
        f"{w}x{h}",
        "-pix_fmt",
        "bgr24",
        "-r",
        "24",
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-crf",
        "13",
        "-threads",
        "2",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-metadata",
        "comment=AI generated virtual presenter - relative motion transfer",
        str(temporary),
    ]
    prev = None
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as enc:
        for j, t in enumerate(positions):
            i = min(t * rate / 24, len(motion) - 1)
            a, b = int(i), min(int(i) + 1, len(motion) - 1)
            frame = drive(actor, motion[a] + (motion[b] - motion[a]) * (i - a))
            if prev is not None:
                enc.stdin.write(intermediate(prev, frame).tobytes())
            enc.stdin.write(frame.tobytes())
            prev = frame
            print(j + 1, len(positions), flush=True)
        if num % 2 == 0:
            enc.stdin.write(prev.tobytes())
        enc.stdin.close()
        if enc.wait():
            raise RuntimeError("encoder failed")
    temporary.replace(dest)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("clip", type=Path)
    ap.add_argument("portrait", type=Path)
    ap.add_argument("result", type=Path)
    ap.add_argument("--source-crop", type=int, nargs=3, required=True)
    ap.add_argument("--target-crop", type=int, nargs=3, required=True)
    args = ap.parse_args()
    transfer(
        *extract(args.clip, args.source_crop),
        args.portrait,
        args.target_crop,
        args.result,
    )
