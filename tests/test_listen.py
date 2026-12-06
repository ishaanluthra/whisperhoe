import unittest

import numpy as np

from whisperhoe.audio import BLOCK, SAMPLE_RATE
from whisperhoe.listen import Endpointer, starts_with_name


def blocks(audio):
    return [audio[i:i + BLOCK] for i in range(0, len(audio) - BLOCK + 1, BLOCK)]


def noise(seconds, level=0.002):
    return (np.random.default_rng(0).standard_normal(int(seconds * SAMPLE_RATE)) * level).astype(np.float32)


def tone(seconds, amp=0.2):
    t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    return (np.sin(2 * np.pi * 220 * t) * amp).astype(np.float32)


class EndpointerTest(unittest.TestCase):
    def run_ep(self, audio, **arm):
        ep = Endpointer()
        ep.arm(**arm)
        for b in blocks(audio):
            ev = ep.feed(b)
            if ev:
                return ev, ep
        return None, ep

    def test_utterance_ends_after_pause(self):
        audio = np.concatenate([noise(1.0), tone(1.5), noise(1.5)])
        ev, ep = self.run_ep(audio, start_timeout_s=5, silence_s=0.8)
        self.assertEqual(ev, "done")
        dur = len(ep.audio()) / SAMPLE_RATE
        self.assertGreater(dur, 1.5)  # speech + pre-roll
        self.assertLess(dur, 3.0)  # cut at the pause, not the whole recording

    def test_timeout_when_nobody_speaks(self):
        ev, _ = self.run_ep(noise(3.0), start_timeout_s=2.0)
        self.assertEqual(ev, "timeout")

    def test_click_is_not_speech(self):
        audio = np.concatenate([noise(0.5), tone(0.03), noise(2.5)])  # one 30 ms blip
        ev, _ = self.run_ep(audio, start_timeout_s=2.5)
        self.assertEqual(ev, "timeout")

    def test_no_timeout_in_dictation(self):
        ev, _ = self.run_ep(noise(4.0), start_timeout_s=None)
        self.assertIsNone(ev)


class NameTest(unittest.TestCase):
    def test_variants(self):
        for text, rest in (("Yoyo.", 0), ("Yo-yo, open YouTube.", 2), ("yo yo volume up", 2),
                           ("Hey yoyo, type hello", 2), ("YoYo", 0), ("Wake up yoyo", 0),
                           ("Wake up, yo-yo. Open Chrome", 2)):
            self.assertEqual(starts_with_name(text, "yoyo"), rest, text)
        for text in ("Yo, what's up man", "Young you", "Toyota is good", "I said yoyo later on"):
            self.assertIsNone(starts_with_name(text, "yoyo"), text)


if __name__ == "__main__":
    unittest.main()
