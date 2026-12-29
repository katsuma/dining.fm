"""uv run --with 'numpy>=2' --with opencv-python-headless python -m unittest tests/talking/test_talking.py"""

import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "lib"))
from talking import lips, motion, voice  # noqa: E402
from talking.rig import Rig  # noqa: E402

REST = {"lean": 0.0, "lift": 0.0, "tilt": 0.0, "nod": 0.0, "wave": 0.0}


class Voice(unittest.TestCase):
    def test_raw_levels_move_to_episode_time_around_music(self):
        raw = np.tile(np.arange(1000.0), (2, 1))
        out = voice.aired(raw, [[1.0, 2.0], [5.0, 6.0]], [0.0, 3.0], 0.0, 4.0)
        self.assertEqual(out[0, 50], 150)
        self.assertEqual(out[0, 200], voice.NOTHING)
        self.assertEqual(out[0, 350], 550)
        self.assertEqual(voice.aired(raw, [[5.0, 6.0]], [3.0], 3.2, 3.8)[1, 0], 520)

    def test_bleed_is_not_speech_but_talking_at_once_is(self):
        loud, bleed = np.zeros(200), np.full(200, -20.0)
        self.assertFalse(voice.speaking(bleed, loud).any())
        self.assertTrue(voice.speaking(loud - 8, loud).all())

    def test_silent_person_rests(self):
        quiet = np.full(300, -60.0)
        poses, mouth = motion.poses(quiet, np.zeros(300), 30, 90, towards=1)
        self.assertLess(max(abs(v) for p in poses for v in p.values()), 1e-6)
        self.assertEqual(mouth.max(), 0)


class Lips(unittest.TestCase):
    def spells(self, level):
        shown = lips.shapes(level, np.full(len(level), -60.0), 30, len(level) * 30 // 100)
        edges = np.flatnonzero(np.diff(shown)) + 1
        return shown, np.diff(np.r_[0, edges, len(shown)])

    def test_silence_is_a_closed_smile(self):
        self.assertFalse(self.spells(np.full(500, -60.0))[0].any())

    def test_never_flickers(self):
        level = np.where(np.arange(1000) // 10 % 2, 0.0, -20.0)  # five syllables a second
        shown, lengths = self.spells(level)
        self.assertGreaterEqual(lengths[1:-1].min(), 4)
        self.assertTrue(shown.any())

    def test_short_remark_opens_once_and_on_time(self):
        level = np.full(300, -60.0)
        level[150:170] = 0.0
        shown, lengths = self.spells(level)
        opened = np.flatnonzero(shown)
        self.assertEqual(len(opened), opened[-1] - opened[0] + 1)
        self.assertGreaterEqual(len(opened), 8)
        self.assertLessEqual(abs(opened[0] / 30 - 1.5), 0.1)


class Picture(unittest.TestCase):
    def test_only_the_one_who_moves_changes(self):
        art = np.full((720, 1280, 3), 255, np.uint8)
        art[410:480, 426:853] = (217, 255, 252)           # the table, in BGR
        cv2.line(art, (426, 408), (852, 408), (0, 0, 0), 4)
        cv2.rectangle(art, (480, 200), (560, 408), (0, 0, 0), 3)
        cv2.rectangle(art, (725, 220), (790, 408), (0, 0, 0), 3)
        cv2.circle(art, (640, 200), 6, (0, 0, 255), -1)   # confetti
        with tempfile.TemporaryDirectory() as tmp:
            cv2.imwrite(f"{tmp}/art.png", art)
            rig = Rig(f"{tmp}/art.png")
        art = art[..., ::-1]
        np.testing.assert_array_equal(rig.frame([REST, REST]), art)
        change = np.abs(rig.frame([REST | {"lean": 3.0}, REST]).astype(int) - art).max(2)
        self.assertGreater(change[200:400, 470:570].max(), 100)
        self.assertLessEqual(change[:, 630:].max(), 1)
        self.assertLessEqual(change[412:].max(), 1)


if __name__ == "__main__":
    unittest.main()
