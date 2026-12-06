import unittest

from whisperhoe.commands.apps import App
from whisperhoe.commands.parser import Action
from whisperhoe.persona import Persona


class PersonaTest(unittest.TestCase):
    def setUp(self):
        self.p = Persona()
        self.chrome = Action("app", "Google Chrome khol raha hoon",
                             {"app": App("Google Chrome", ["/usr/bin/google-chrome-stable"])})

    def test_repeat_last(self):
        self.assertIsNone(self.p.resolve("phir se"))
        self.p.ran(Action("volume", "Volume +10%", {}), "Volume +10%")
        self.assertEqual(self.p.resolve("phir se").kind, "volume")
        self.assertEqual(self.p.resolve("dobara karo").kind, "volume")
        self.assertIsNone(self.p.resolve("phir se chrome kholo"))  # not a bare repeat

    def test_close_last_app(self):
        self.p.ran(self.chrome, "x")
        a = self.p.resolve("isko band karo")
        self.assertEqual(a.kind, "killapp")
        self.assertTrue(a.confirm)
        self.assertIn("google-chrome-stable", a.args["names"])

    def test_failures_and_confirm_spoken_in_english(self):
        a = Action("screen", "x", {"target": "foo"})
        self.assertEqual(self.p.ran(a, "Screen pe 'foo' nahi mila")[2], "I couldn't find that.")
        kill = Action("killapp", "Google Chrome band karun?", {}, True)
        self.assertEqual(self.p.confirm_line(kill), "Close Google Chrome?")
        self.assertEqual(self.p.ran(Action("info", "Abhi 03:05 PM"), "Abhi 03:05 PM")[2], "It's 03:05 PM")

    def test_risky_not_repeated(self):
        self.p.ran(Action("shell", "Command: ls", {"cmd": "ls"}, True), "exit 0")
        self.assertIsNone(self.p.resolve("phir se"))

    def test_replies_vary_and_name_app(self):
        label, reply, spoken = self.p.ran(self.chrome, "x")
        self.assertEqual(label, "Opening")
        self.assertIn("Chrome", reply)
        self.assertEqual(reply, spoken)
        replies = {self.p.ran(self.chrome, "x")[1] for _ in range(12)}
        self.assertGreater(len(replies), 1)


if __name__ == "__main__":
    unittest.main()
