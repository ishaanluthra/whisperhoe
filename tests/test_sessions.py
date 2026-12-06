import asyncio

import numpy as np
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from whisperhoe import app as app_mod
from whisperhoe import screen
from whisperhoe.app import App
from whisperhoe.commands.apps import App as DesktopApp
from whisperhoe.commands.apps import AppIndex
from whisperhoe.commands.parser import Action
from whisperhoe.config import Config
from whisperhoe.learn import Learner
from whisperhoe.persona import Persona


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.typed, self.ran, self.clicks = [], [], []
        cfg = Config()
        cfg.voice = cfg.wake = False
        self.app = App(cfg)
        self.app.learn = Learner(Path(tempfile.mkdtemp()))
        self.app.persona = Persona()
        self.app.stt = mock.Mock()
        self.app.apps = AppIndex([DesktopApp("Google Chrome", ["/usr/bin/chrome"], ["Google Chrome"])])
        patches = [
            mock.patch.object(app_mod, "type_text", lambda text, paste=True: self.typed.append(text)),
            mock.patch.object(app_mod.commands, "run", lambda a: self.ran.append(a) or a.desc),
            mock.patch.object(screen, "click_at", lambda x, y, b=1, c=1: self.clicks.append((x, y, b, c))),
            mock.patch.object(screen, "screen_size", lambda: (900, 900)),
            mock.patch.object(app_mod, "is_terminal", lambda: False),
            mock.patch.object(screen, "targets", lambda: [screen.Target(0, 0, 20, 20, "File"),
                                                          screen.Target(40, 0, 20, 20, "Edit")]),
            mock.patch.object(screen, "activate", lambda t, b=1, c=1: self.clicks.append((*t.center, b, c))),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def go(self, coro):
        async def wrapper():
            self.app.loop = asyncio.get_running_loop()
            return await coro
        return asyncio.run(wrapper())

    def test_dictation_flow(self):
        a = self.app
        self.go(a._start_session("dictation"))
        for said in ("hello world", "how are you", "new line", "next", "galat", "Stop dictation."):
            self.go(a._dictate_more(said))
        self.assertEqual(self.typed, ["hello world", " how are you", "next"])
        keys = [x.args for x in self.ran]
        self.assertEqual(keys[0], {"keys": ["Return"]})
        self.assertEqual(keys[1], {"keys": ["BackSpace"], "repeat": 4})  # "galat" removed "next"
        self.assertIsNone(a.session)

    def test_type_once(self):
        a = self.app
        self.go(a._start_session("type_once"))
        self.assertEqual(a.session, "type_once")
        a.session = None  # what _process does before typing
        self.go(a._type("Kal meeting hai"))
        self.assertEqual(self.typed, ["Kal meeting hai"])

    def test_risky_by_voice_needs_hotkey(self):
        a = self.app
        a.cfg.hotkey_command = "Alt_R"  # the safety gate needs a confirm key
        a.source = "voice"
        self.go(a._command("run ls"))
        self.assertTrue(a.pending and a.pending_needs_key)
        self.go(a._command("yes"))  # spoken yes is refused
        self.assertEqual(self.ran, [])
        self.assertIsNotNone(a.pending)
        a.source = "hotkey"
        self.go(a._command("yes"))  # Right Alt + yes runs it
        self.assertEqual([x.kind for x in self.ran], ["shell"])

    def test_risky_by_voice_refused_without_hotkey(self):
        a = self.app
        a.source = "voice"  # default config: no hotkey, handsfree_risky off
        self.go(a._command("run ls"))
        self.assertIsNone(a.pending)
        self.go(a._command("yes"))
        self.assertEqual(self.ran, [])
        a.cfg.handsfree_risky = True  # explicit opt-in: spoken yes works
        self.go(a._command("run ls"))
        self.go(a._command("yes"))
        self.assertEqual([x.kind for x in self.ran], ["shell"])

    def test_close_app_by_voice_confirms_by_voice(self):
        a = self.app
        a.source = "voice"
        self.go(a._command("chrome band karo"))
        self.assertFalse(a.pending_needs_key)
        self.go(a._command("haan"))
        self.assertEqual([x.kind for x in self.ran], ["killapp"])

    def test_voice_enter_in_terminal_needs_hotkey(self):
        a = self.app
        a.cfg.hotkey_command = "Alt_R"  # the safety gate needs a confirm key
        a.source = "voice"
        with mock.patch.object(app_mod, "is_terminal", lambda: True):
            self.go(a._command("press enter"))
            self.assertTrue(a.pending and a.pending_needs_key)
            self.go(a._command("yes"))  # spoken yes refused
            self.assertEqual(self.ran, [])
            self.go(a._command("press control m"))  # still pending, still blocked
            a.source = "hotkey"
            self.go(a._command("yes"))
        self.assertEqual([x.args["keys"] for x in self.ran], [["Return"]])

    def test_voice_enter_outside_terminal_runs(self):
        a = self.app
        a.source = "voice"
        self.go(a._command("press enter"))  # is_terminal patched False in setUp
        self.assertEqual([x.args["keys"] for x in self.ran], [["Return"]])

    def test_no_enter_in_terminal_dictation(self):
        a = self.app
        self.go(a._start_session("dictation"))
        with mock.patch.object(app_mod, "is_terminal", lambda: True):
            self.go(a._dictate_more("new line"))
        self.assertEqual(self.ran, [])

    def test_named_utterance_verified_by_main_model(self):
        a = self.app
        a.listener = None
        a.stt.transcribe = lambda audio: "Yo, what's up man"  # spotter false alarm
        self.go(a._process(np.zeros(16000, np.float32), "voice", named=True))
        self.assertEqual(self.ran, [])  # ignored quietly
        a.stt.transcribe = lambda audio: "Yoyo, volume up"
        self.go(a._process(np.zeros(16000, np.float32), "voice", named=True))
        self.assertEqual([x.kind for x in self.ran], ["volume"])

    def test_conversation_until_bye(self):
        a = self.app
        a.listener = None
        a.conversing = True
        for said in ("volume up", "naya tab", "Bye-bye."):
            a.stt.transcribe = lambda audio, s=said: s
            self.go(a._process(np.zeros(16000, np.float32), "voice"))
        self.assertEqual([x.kind for x in self.ran], ["volume", "keys"])
        self.assertFalse(a.conversing)

    def test_conversation_types_non_commands(self):
        a = self.app
        a.listener = None
        a.conversing, a.source = True, "voice"
        a.stt.transcribe = lambda audio: "kal subah meeting hai, yaad rakhna"
        self.go(a._process(np.zeros(16000, np.float32), "voice"))
        self.assertEqual(self.typed, ["kal subah meeting hai, yaad rakhna"])
        self.assertTrue(a.conversing)

    def test_screen_click_one_match_presses_it(self):
        a = self.app
        found = [screen.Target(100, 100, 40, 20, "Subscribe")]
        with mock.patch.object(screen, "locate", lambda target, nth=1: found):
            msg = self.go(a._execute(Action("screen", "Click subscribe", {"target": "subscribe", "nth": 1})))
        self.assertEqual(self.clicks, [(120, 110, 1, 1)])
        self.assertIn("Subscribe", msg)

    def test_screen_click_ambiguous_asks_which(self):
        a = self.app
        found = [screen.Target(0, 0, 20, 20, "Share"), screen.Target(0, 300, 20, 20, "Share")]
        with mock.patch.object(screen, "locate", lambda target, nth=1: found):
            msg = self.go(a._execute(Action("screen", "Click share", {"target": "share", "nth": 1})))
        self.assertEqual((a.session, len(a.targets), self.clicks), ("numbers", 2, []))
        self.assertIn("Which", msg)
        self.go(a._pick("do"))
        self.assertEqual(self.clicks, [(10, 310, 1, 1)])

    def test_play_falls_back_to_search(self):
        a = self.app
        with mock.patch.object(screen, "locate", lambda target, nth=1: []):
            msg = self.go(a._execute(Action("screen", "Play x", {"target": "x", "fallback_url": "https://y"})))
        self.assertEqual([r.kind for r in self.ran], ["url"])
        self.assertIn("Searching", msg)

    def test_timer_set_status_ring_cancel(self):
        a = self.app
        rang = []
        a.say = rang.append

        async def flow():
            a.loop = asyncio.get_running_loop()
            msg = await a._execute(Action("timer", "Timer", {"seconds": 0.05, "label": "tea"}))
            self.assertEqual(msg, "Timer set for 0 seconds for tea.")
            self.assertIn("tea", a._timer(Action("timer_status", "")))
            await asyncio.sleep(0.15)
            self.assertEqual(rang, ["Reminder: tea."])
            await a._execute(Action("timer", "Timer", {"seconds": 60, "label": ""}))
            self.assertEqual(a._timer(Action("timer_cancel", "")), "Cancelled 1 timer.")
        with mock.patch("whisperhoe.voice.chime", lambda: None):
            asyncio.run(flow())

    def test_routine_record_and_run(self):
        a = self.app
        a.source = "voice"
        with mock.patch.object(app_mod, "ROUTINES", Path(tempfile.mkdtemp()) / "r.json"):
            self.go(a._command("start recording routine study mode"))
            self.go(a._command("volume badhao"))
            self.go(a._command("naya tab"))
            self.go(a._command("stop recording"))
            self.assertEqual(a._routines(), {"study mode": ["volume badhao", "naya tab"]})
            self.ran.clear()
            with mock.patch.object(app_mod.asyncio, "sleep", mock.AsyncMock()):
                self.go(a._command("study mode"))  # just the name runs it
            self.assertEqual([x.kind for x in self.ran], ["volume", "keys"])

    def test_quick_answers(self):
        from whisperhoe.app import _answer
        self.assertEqual(_answer({"what": "calc", "text": "25 * 48"}), "That's 1,200.")
        self.assertIn("Battery", _answer({"what": "battery"}))

    def test_grid_zoom_and_click(self):
        a = self.app
        self.go(a._start_session("grid"))
        self.go(a._pick("paanch"))  # centre cell
        self.assertEqual(a.grid_stack[-1], (300, 300, 300, 300))
        self.go(a._pick("click"))
        self.assertEqual(self.clicks, [(450, 450, 1, 1)])
        self.assertIsNone(a.session)

    def test_numbers_click(self):
        a = self.app
        self.go(a._start_session("numbers"))
        self.go(a._pick("2"))
        self.assertEqual(self.clicks, [(50, 10, 1, 1)])
        self.assertIsNone(a.session)

    def test_undo_inverts_last_action(self):
        a = self.app
        a.persona.last = Action("url", "x", {"url": "https://youtube.com"})
        self.assertEqual(a._undo_action().args, {"keys": ["ctrl+w"]})
        a.persona.last = Action("volume", "x", {"args": ["set-sink-volume", "@DEFAULT_SINK@", "+10%"]})
        self.assertEqual(a._undo_action().args["args"][-1], "-10%")
        a.persona.last = Action("type", "x", {"text": "hello"})
        self.assertEqual(a._undo_action().args, {"keys": ["BackSpace"], "repeat": 5})
        chrome = a.apps.apps[0]
        a.persona.last = Action("app", "x", {"app": chrome})
        undo = a._undo_action()
        self.assertEqual((undo.kind, undo.confirm), ("killapp", True))


if __name__ == "__main__":
    unittest.main()


class SubmitKeysTest(unittest.TestCase):
    def test_variants(self):
        from whisperhoe.app import submits_line
        for keys in (["Return"], ["ctrl+m"], ["ctrl+shift+m"], ["Control_L+j"], ["KP_Enter"], ["Return Return"]):
            self.assertTrue(submits_line(keys), keys)
        for keys in (["ctrl+c"], ["m"], ["shift+j"], ["alt+Tab"], ["ctrl+BackSpace"]):
            self.assertFalse(submits_line(keys), keys)


class TerminalDetectTest(unittest.TestCase):
    def test_fails_closed_and_matches_variants(self):
        from whisperhoe import inject
        for cls, expect in (("", True), ("kitty", True), ("org.wezfurlong.wezterm", True),
                            ("st-256color", True), ("firefox", False), ("google-chrome", False)):
            with mock.patch.object(inject, "_focused_class", lambda c=cls: c):
                self.assertEqual(inject.is_terminal(), expect, cls)
