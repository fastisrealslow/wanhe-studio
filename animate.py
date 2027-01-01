"""Generate a performance from an original portrait, with speech-driven poses.

The 21 3D facial landmarks are fed to the neural feature volume renderer.
No face search, face recognition, third-party motion video or lip replacement.
"""

from math import cos, exp, sin

import cv2
import numpy as np
import onnxruntime as ort

from models import CACHE


def network(name):
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 3
    opts.inter_op_num_threads = 1
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_EXTENDED
    model = ort.InferenceSession(
        str(CACHE / (name + ".onnx")),
        sess_options=opts,
        providers=["CPUExecutionProvider"],
    )
    names = [t.name for t in model.get_inputs()]

    def run(*data, **kw):
        src = kw or dict(zip(names, data, strict=True))
        return model.run(
            None, {k: np.ascontiguousarray(v, dtype=np.float32) for k, v in src.items()}
        )

    run.names = names
    return run


def degrees(logits):
    p = np.exp(logits[0] - logits.max())
    return float(p @ np.arange(66) / p.sum() * 3 - 97.5)


def matrix(p, y, r):
    a, b, c = np.deg2rad([p, y, r])
    px = np.array([[1, 0, 0], [0, cos(a), -sin(a)], [0, sin(a), cos(a)]])
    py = np.array([[cos(b), 0, sin(b)], [0, 1, 0], [-sin(b), 0, cos(b)]])
    pr = np.array([[cos(c), -sin(c), 0], [sin(c), cos(c), 0], [0, 0, 1]])
    return (pr @ py @ px).T.astype(np.float32)


def pulse(t, mid, width):
    return exp(-(((t - mid) / width) ** 2))


class Actor:
    def __init__(self, path, crop):
        frame = cv2.imread(str(path))
        if frame is None:
            raise ValueError("missing portrait")
        self.frame = frame
        self.x, self.y, self.n = crop
        x, y, n = crop
        region = frame[y : y + n, x : x + n].copy()
        if region.shape[:2] != (n, n):
            raise ValueError("invalid crop")
        v = cv2.resize(region, (256, 256), interpolation=cv2.INTER_AREA)
        image = v[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255.0
        self.features = network("appearance_feature_extractor")(image)[0]
        p, yaw, r, self.trans, expr, self.scale, kp = network("motion_extractor")(image)
        self.trans[:, 2] = 0
        self.k = kp.reshape(1, -1, 3)
        self.expr = expr.reshape(1, -1, 3)
        self.angles = np.array(list(map(degrees, [p, yaw, r])))
        self.source = self.pose(0, 0, 0)
        self.stitch = network("stitching_stitching")
        self.eye = network("stitching_eye")
        self.decoder = network("warping_spade")
        print(
            "3D renderer",
            self.decoder.names,
            "initial angles",
            self.angles.round(2),
            flush=True,
        )
        # Soft boundary stays outside the eyes and mask. Retain the original background.
        h, w = np.mgrid[:n, :n] / n
        self.mask = np.minimum.reduce([w, 1 - w, h, 1 - h])
        self.mask = np.clip((self.mask - 0.025) / 0.145, 0, 1)
        self.mask = (self.mask**2 * (3 - 2 * self.mask))[..., None].astype(np.float32)

    def pose(self, p, y, r):
        return (
            self.scale.reshape(1, 1, 1)
            * (self.k @ matrix(*(self.angles + [p, y, r])) + self.expr)
            + self.trans[:, None, :]
        )

    def frame_at(self, t, env, beats, phase=0):
        blink = max(
            pulse(t, x + 0.07 * phase, 0.088)
            for x in (1.13, 4.57, 7.12, 10.97, 14.21, 18.4, 22.1, 25.9, 30.1)
        )
        nod = sum(
            pulse(t, m + 0.21, 0.21) - 0.6 * pulse(t, m + 0.52, 0.32) for m in beats
        )
        p = 0.95 * sin(2.6 * t) + 1.18 * sin(0.93 * t + phase) + nod * 2.1
        y = 2.85 * sin(1.31 * t + phase) + 1.25 * sin(2.41 * t)
        r = 2.1 * sin(0.91 * t + phase) + sin(1.91 * t) - 2.6 * pulse(t, 1.88, 0.49)
        d = self.pose(p, y, r)
        d[:, :, 1] += 0.0019 * env + 0.0025 * sin(t * 2)
        return self.decode(d, blink)

    def decode(self, d, blink=0.0):
        pair = np.concatenate([self.source.reshape(1, 63), d.reshape(1, 63)], axis=1)
        corr = self.stitch(pair)[0]
        d += corr[:, :63].reshape(1, 21, 3)
        d[:, :, :2] += corr[:, 63:].reshape(1, 1, 2)
        if blink > 0.001:
            eye = self.eye(
                np.concatenate(
                    [self.source.reshape(1, 63), [[0.34, 0.34, 0.02]]], axis=1
                )
            )[0]
            d += eye.reshape(1, 21, 3) * blink
        values = {
            k: (
                self.features
                if "feature" in k
                else self.source
                if "source" in k or k in ("kp_s", "x_s")
                else d
            )
            for k in self.decoder.names
        }
        im = self.decoder(**values)[0][0]
        if im.shape[0] == 3:
            im = im.transpose(1, 2, 0)
        if not np.isfinite(im).all() or im.std() < 0.02:
            raise ValueError("empty decoded image")
        im = im[:, :, ::-1]
        if im.max() <= 1.1:
            im = im * 255
        x, y, n = self.x, self.y, self.n
        im = cv2.resize(im, (n, n), interpolation=cv2.INTER_CUBIC)
        a = self.frame.copy()
        roi = a[y : y + n, x : x + n]
        roi[:] = np.clip(roi * (1 - self.mask) + im * self.mask, 0, 255).astype("uint8")
        return a
