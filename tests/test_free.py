import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from bilibili import payload
from drive import smooth
from footage import prepare, probe
from render import titles


class FreeTests(unittest.TestCase):
    def test_neutral_pose(self):
        a = np.tile(np.arange(69, dtype=float), (24, 1))
        self.assertTrue(np.allclose(smooth(a, 24), 0))
        a[0, 0] = np.nan
        with self.assertRaises(ValueError):
            smooth(a, 24)

    def test_phone_import(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "input"
            src.mkdir()
            out = Path(d) / "clean"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=gray:s=180x320:r=30:d=3",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=r=24000:cl=mono",
                    "-shortest",
                    "-metadata",
                    "title=removed",
                    "-t",
                    "3",
                    "-c:v",
                    "libx264",
                    "-c:a",
                    "aac",
                    src / "test.mp4",
                ],
                check=True,
            )
            shots = prepare(src, out, "camera")
            meta = probe(out / shots[0]["file"])
            self.assertEqual(len(meta["streams"]), 1)
            self.assertNotIn("removed", json.dumps(meta))
            self.assertEqual(shots[0]["frames"], 72)
            with self.assertRaises(ValueError):
                prepare(src, out, "camera")

    def test_camera_label(self):
        with tempfile.TemporaryDirectory() as d:
            titles(Path(d), [[0.1, 1.4, "早睡。"]], 2, camera=True)
            s = (Path(d) / "sub.ass").read_text()
            self.assertIn("AI 配音", s)
            self.assertNotIn("虚拟人物", s)
            item = json.loads(Path("sample.json").read_text())
            message = payload(
                dict(item, camera=True), "FIXTURE", "https://i0.hdslb.com/bfs/test.jpg"
            )
            self.assertIn("真人出镜", message["desc"])
            self.assertEqual(message["creation_statement"], {"id": 1})
