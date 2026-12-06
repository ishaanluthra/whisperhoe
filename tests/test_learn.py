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

    def test_junk_is_not_learned(self):
        for miss, hit in (("yo yo", "right corner"), ("hm", "oop"), ("alt plus one", "press the enter key"),
                          ("god", "open helium"), ("click spiderman brand new day", "click play"),
                          ("pres the alt key", "press 1"), ("flex shrub", "click shub")):
            self.l.result(miss, None, False)
            self.l.result(hit, act(), True)
        self.assertEqual(self.l.aliases, {})
        self.l.result("open filevox", None, False)
        self.l.result("open firefox", act(), True)
        self.assertEqual(self.l.rewrite("open filevox"), "open firefox")
        self.l.result("presenter", None, False)
        self.l.result("press the enter key", act(), True)
        self.assertEqual(self.l.rewrite("presenter"), "press the enter key")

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
