import unittest
import numpy as np
from check import stability
from cut import continuous


class CameraTests(unittest.TestCase):
    def test_no_flash(self):
        y = np.zeros((24, 169, 180))
        y[12:] += 6
        with self.assertRaises(ValueError):
            stability(y)

    def test_no_jump(self):
        y = np.full((24, 169, 180), 110)
        y[12:, :, :90] += 18
        y[12:, :, 90:] -= 18
        with self.assertRaises(ValueError):
            stability(y)

    def test_no_scene_change(self):
        sources = [dict(file=str(i), frames=80) for i in range(4)]
        with self.assertRaises(ValueError):
            continuous(150, sources, "0")
        plan = continuous(150, [dict(s, take="same") for s in sources], "0")
        self.assertTrue(all(x["zoom"] == 1 and x["frames"] == x["out"] for x in plan))
        for a, b in zip(plan, plan[1:]):
            self.assertEqual(a["start"] + a["out"], 80)
            self.assertEqual(b["start"], 0)
            self.assertEqual(int(b["file"]), int(a["file"]) + 1)
