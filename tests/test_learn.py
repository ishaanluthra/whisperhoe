import tempfile
import unittest
from pathlib import Path

from whisperhoe.commands.parser import Action
from whisperhoe.learn import Learner


def act(kind="app", confirm=False, **args):
    return Action(kind, "x", args, confirm)


class LearnTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.l = Learner(self.dir)

    def test_miss_then_success_learns_alias(self):
        self.l.result("krom kholo", None, False)
        self.l.result("chrome kholo", act(), True)
        self.assertEqual(self.l.rewrite("krom kholo"), "chrome kholo")
        self.assertEqual(self.l.rewrite("kroom kholo"), "chrome kholo")  # near match
        self.assertEqual(Learner(self.dir).rewrite("krom kholo"), "chrome kholo")  # persisted

    def test_risky_and_alias_results_not_learned(self):
        self.l.result("bad phrase", None, False)
        self.l.result("run ls", act("shell", confirm=True), True)
        self.assertEqual(self.l.aliases, {})
        self.l.result("bad phrase", None, False)
        self.l.result("chrome kholo", act(), True, learn=False)
        self.assertEqual(self.l.aliases, {})

    def test_unrelated_text_unchanged(self):
        self.assertEqual(self.l.rewrite("volume badhao"), "volume badhao")

    def test_vocab_to_hotwords(self):
        for _ in range(2):
            self.l.note_dictation("kal Rahul aur Priya ke saath")
        self.assertEqual(set(self.l.hotwords().split(", ")), {"Rahul", "Priya"})

    def test_forget(self):
        self.l.result("krom kholo", None, False)
        self.l.result("chrome kholo", act(), True)
        self.assertEqual(self.l.forget("krom"), 1)
        self.assertEqual(self.l.rewrite("krom kholo"), "krom kholo")


if __name__ == "__main__":
    unittest.main()
