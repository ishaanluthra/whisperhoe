import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from whisperhoe import app as app_mod
from whisperhoe import screen
from whisperhoe.app import App, _plan_is_risky
from whisperhoe.brain import parse_steps
from whisperhoe.commands.apps import App as DesktopApp
from whisperhoe.commands.apps import AppIndex
from whisperhoe.config import Config
from whisperhoe.learn import Learner
from whisperhoe.persona import Persona


class ParseTest(unittest.TestCase):
    def test_tool_call_and_plain_text(self):
        msg = {"tool_calls": [{"function": {"name": "act", "arguments": json.dumps(
            {"steps": [{"action": "open_url", "value": "https://x.com"}, {"action": "rm", "value": "x"}]})}}]}
        self.assertEqual(parse_steps(msg), [{"action": "open_url", "value": "https://x.com"}])
        self.assertEqual(parse_steps({"content": "Paris."}), [{"action": "say", "value": "Paris."}])
        self.assertEqual(parse_steps({"tool_calls": [{"function": {"name": "act", "arguments": "{bad"}}]}), [])

    def test_risk(self):
        self.assertTrue(_plan_is_risky([{"action": "type", "value": "hi"}, {"action": "keys", "value": "Return"}]))
        self.assertTrue(_plan_is_risky([{"action": "click", "value": "Send"}]))
        self.assertFalse(_plan_is_risky([{"action": "open_url", "value": "https://www.google.com/search?q=a"},
                                         {"action": "keys", "value": "Return"}]))
        self.assertFalse(_plan_is_risky([{"action": "say", "value": "hello"}]))
        # prompt-injection defences: unknown sites or extra URL data, and permission clicks, are confirmed
        self.assertFalse(_plan_is_risky([{"action": "open_url", "value": "https://www.youtube.com/results?search_query=lofi"}]))
        self.assertTrue(_plan_is_risky([{"action": "open_url", "value": "https://evil.example/?d=secret"}]))
        self.assertTrue(_plan_is_risky([{"action": "open_url", "value": "https://www.google.com/search?q=x&exfil=1"}]))
        self.assertTrue(_plan_is_risky([{"action": "open_url", "value": "http://youtube.com"}]))
        self.assertTrue(_plan_is_risky([{"action": "click", "value": "Allow"}]))
        for url in ("https://www.google.com/url?q=https://evil.example",  # open redirect
                    "https://www.google.com/amp/s/evil.example",
                    "https://www.google.com/search?q=https://evil.example/x",
                    "https://www.google.com/search?q=evil.example",
                    "https://evil.google.com.attacker.io/search?q=x",
                    "https://www.youtube.com/redirect?q=https://evil.example"):
            self.assertTrue(_plan_is_risky([{"action": "open_url", "value": url}]), url)
        for url in ("https://www.youtube.com/results?search_query=lofi+beats", "https://www.google.com/search?q=weather",
                    "https://www.github.com/", "https://github.com"):
            self.assertFalse(_plan_is_risky([{"action": "open_url", "value": url}]), url)


class BrainFlowTest(unittest.TestCase):
    def setUp(self):
        self.typed, self.ran, self.said = [], [], []
        cfg = Config()
        cfg.voice = cfg.wake = False
        a = self.app = App(cfg)
        a.learn = Learner(Path(tempfile.mkdtemp()))
        a.persona = Persona()
        a.stt = mock.Mock()
        a.apps = AppIndex([DesktopApp("Google Chrome", ["/usr/bin/chrome"], ["Google Chrome"])])
        a.brain = mock.Mock(ready=True)
        a.say = self.said.append
        a.source = "voice"
        for p in (mock.patch.object(app_mod, "type_text", lambda t, paste=True, raw=False: self.typed.append(t)),
                  mock.patch.object(app_mod.commands, "run", lambda x: self.ran.append(x) or x.desc),
                  mock.patch.object(app_mod, "is_terminal", lambda: False),
                  mock.patch.object(app_mod, "_brain_context", lambda include, req="": "ctx"),
                  mock.patch.object(app_mod.asyncio, "sleep", mock.AsyncMock())):
            p.start()
            self.addCleanup(p.stop)

    def go(self, coro):
        async def wrapper():
            self.app.loop = asyncio.get_running_loop()
            return await coro
        return asyncio.run(wrapper())

    def test_question_is_answered(self):
        self.app.brain.plan = lambda text, ctx: [{"action": "say", "value": "Its capital is Paris."}]
        self.go(self.app._command("france ki capital kya hai"))
        self.assertEqual(self.said, ["Its capital is Paris."])

    def test_multi_step_task_runs(self):
        self.app.brain.plan = lambda text, ctx: [
            {"action": "open_url", "value": "https://www.youtube.com/results?search_query=lofi"},
            {"action": "wait", "value": "2"}, {"action": "command", "value": "teesra video kholo"}]
        self.go(self.app._command("youtube pe lofi dhundh ke teesra video chala de bhai please"))
        self.assertEqual([x.kind for x in self.ran], ["url", "tile"])

    def test_sending_plan_asks_first(self):
        self.app.brain.plan = lambda text, ctx: [{"action": "type", "value": "I'll be there by 8."},
                                                 {"action": "keys", "value": "Return"}]
        self.go(self.app._command("reply kar do ki main 8 baje tak aa jaunga"))
        self.assertIsNotNone(self.app.pending)
        self.assertEqual(self.typed, [])
        self.go(self.app._command("haan"))
        self.assertEqual(self.typed, ["I'll be there by 8."])
        self.assertEqual([x.args["keys"] for x in self.ran], [["Return"]])

    def test_brain_cannot_run_shell(self):
        self.app.brain.plan = lambda text, ctx: [{"action": "command", "value": "run rm -rf ~"}]
        self.go(self.app._command("mera sab saaf kar do"))
        self.assertEqual(self.ran, [])
        self.assertIsNone(self.app.pending)

    def test_show_and_fullscreen_steps_aside(self):
        logged, views = [], []
        self.app.ui = mock.Mock(log=lambda k, t: logged.append((k, t)), view=lambda n, on: views.append((n, on)))
        self.app.fullscreen = True
        self.app.brain.plan = lambda text, ctx: [{"action": "say", "value": "Here it is."},
                                                 {"action": "show", "value": "1. one 2. two"},
                                                 {"action": "type", "value": "hi"}]
        self.go(self.app._command("is page ka summary dikha do aur hi likh do please"))
        self.assertIn(("answer", "1. one 2. two"), logged)
        self.assertEqual(views, [("fullscreen", False)])  # typing needs the real app in front
        self.assertEqual(self.typed, ["hi"])

    def test_click_step_uses_screen(self):
        self.app.brain.plan = lambda text, ctx: [{"action": "click", "value": "Show more"}]
        clicked = []
        with mock.patch.object(screen, "locate", lambda t, nth=1: [screen.Target(0, 0, 10, 10, "Show more")]), \
                mock.patch.object(screen, "activate", lambda t, b=1, c=1: clicked.append(t.label)):
            self.go(self.app._command("description ka baaki hissa bhi dikha do yaar"))
        self.assertEqual(clicked, ["Show more"])


if __name__ == "__main__":
    unittest.main()
