import unittest

from cut import plan


class EditTests(unittest.TestCase):
    def setUp(self):
        self.clips = [dict(file=str(i), frames=80) for i in range(4)]
        self.lines = [[0.1, 2, "甲"], [2.5, 4.1, "乙"], [4.5, 6.7, "丙"], [7, 9, "丁"]]

    def test_hold_voice_and_cut_between_words(self):
        seq = plan(228, self.lines, self.clips, "001")
        self.assertEqual(len(seq), 4)
        self.assertEqual(len({x["file"] for x in seq}), 4)
        self.assertEqual(sum(x["out"] for x in seq), 228)
        self.assertEqual(seq, plan(228, self.lines, self.clips, "001"))
        for i in range(3):
            t = sum(x["out"] for x in seq[: i + 1]) / 24
            self.assertTrue(self.lines[i][1] <= t <= self.lines[i + 1][0])
        for shot in seq:
            self.assertLessEqual(shot["start"] + shot["frames"], 80)

    def test_insufficient_assets_fail_closed(self):
        with self.assertRaises(ValueError):
            plan(800, self.lines, self.clips, "001")
