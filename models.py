"""Download only the pinned, inference-only assets. No third-party Python is executed."""

import hashlib
import os
import subprocess
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CACHE = Path(os.getenv("WANHE_CACHE", ".cache")).resolve()
TTS = "kokoro-int8-multi-lang-v1_1"
VOICE = CACHE / TTS
HOST = "https://huggingface.co/erivandev/liveportrait-onnx/resolve/4062d54195acace9126d3518f64706f0c9f50fa8/"
FILES = {
    "appearance_feature_extractor.onnx": "61bf6d92db710127dfd63e7b967b6e568badb28cf96e170460743f54c03e25b4",
    "motion_extractor.onnx": "9fa209325530722c193508c06b9cefc8730c755da70cc4b77c29739cc1f815c2",
    "stitching_eye.onnx": "2dbb4b876e5265648e0be3c63d78520a727085858fe3af9d11a91d1c581f9ca8",
    "stitching_stitching.onnx": "fa7476e1daf3fb5ad95406f848239de974bb3e9785595793857971d2c1761b3d",
    "warping_spade.onnx": "df9f89f5ebab91d1ed011a0f1d1c60ad3d617b1a837b0bffdccb8e21f1598cf8",
    "model.tbz": "6ea79a9e7384721688b715d0fd4075a057559ca98e82b17760ead993918c777c",
}


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def get(key):
    path = CACHE / key
    if not path.exists() or sha(path) != FILES[key]:
        url = (
            (
                "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
                + TTS
                + ".tar.bz2"
            )
            if key == "model.tbz"
            else HOST + key
        )
        tmp = path.with_suffix(".partial")
        subprocess.run(
            [
                "curl",
                "--proto",
                "=https",
                "-fsSL",
                "--retry",
                "3",
                "--max-time",
                "600",
                url,
                "-o",
                tmp,
            ],
            check=True,
        )
        if sha(tmp) != FILES[key]:
            raise ValueError("checksum mismatch for " + key)
        tmp.replace(path)
    if key == "model.tbz":
        with tarfile.open(path) as package:
            package.extractall(CACHE, filter="data")
    print("verified", key, flush=True)


def check():
    import onnxruntime as ort

    for key in FILES:
        if key.endswith("onnx"):
            m = ort.InferenceSession(
                str(CACHE / key), providers=["CPUExecutionProvider"]
            )
            print(
                key,
                [(v.name, v.shape, v.type) for v in m.get_inputs() + m.get_outputs()],
                flush=True,
            )
            del m


if __name__ == "__main__":
    CACHE.mkdir(exist_ok=True, parents=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(get, FILES))
    check()
