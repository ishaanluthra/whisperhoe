import unittest

from whisperhoe.commands.apps import App, AppIndex
from whisperhoe.commands.parser import answer, dictation_edit, number_in, parse, parse_pick
from whisperhoe.commands.text import plain

APPS = AppIndex([
    App("Google Chrome", ["chrome"], ["Google Chrome", "google-chrome", "Web Browser"]),
    App("Visual Studio Code", ["code"], ["Visual Studio Code", "code"]),
    App("Spotify", ["spotify"], ["Spotify", "spotify"]),
    App("Alacritty", ["alacritty"], ["Alacritty", "Alacritty", "Terminal"]),
])

CASES = [
    ("chrome kholo", "app", "Google Chrome"),
    ("krom kholo", "app", "Google Chrome"),
    ("क्रोम खोलो", "app", "Google Chrome"),
    ("vs code khol do", "app", "Visual Studio Code"),
    ("terminal chalao", "app", "Alacritty"),
    ("youtube kholo", "url", "youtube.com"),
    ("yutyub khol do", "url", "youtube.com"),
    ("github.com kholo", "url", "github.com"),
    ("youtube pe lofi music lagao", "url", "search_query=lofi"),
    ("arijit singh ke gaane lagao", "screen", "search_query=arijit"),
    ("teesra video kholo", "tile", "'nth': 3"),
    ("video 2 chalao", "tile", "'nth': 2"),
    ("play the first video", "tile", "'nth': 1"),
    ("last movie kholo", "tile", "'nth': -1"),
    ("bugatti wala video chalao", "screen", "bugatti"),
    ("python tutorial search karo", "url", "q=python"),
    ("google pe weather dhundo", "url", "q=weather"),
    ("naya tab kholo", "keys", "ctrl+t"),
    ("tab band karo", "keys", "ctrl+w"),
    ("agla tab", "keys", "ctrl+Tab"),
    ("page refresh karo", "keys", "F5"),
    ("neeche scroll karo", "keys", "Next"),
    ("upar scroll karo", "keys", "Prior"),
    ("volume badhao", "volume", "+10%"),
    ("awaz kam karo", "volume", "-10%"),
    ("volume 40 kar do", "volume", "40%"),
    ("mute karo", "volume", "1"),
    ("agla gaana", "media", "next"),
    ("ruko", "media", "pause"),
    ("chrome band karo", "killapp", "Google Chrome"),
    ("band karo", "closewin", ""),
    ("run ls -la", "shell", "ls -la"),
    ("terminal me df -h chalao", "shell", "df -h"),
    ("hello world likho", "type", "hello world"),
    ("likho hi bhai kaise ho", "type", "hi bhai kaise ho"),
    ("copy karo", "keys", "ctrl+c"),
    ("sab select karo", "keys", "ctrl+a"),
    ("time kya hai", "info", "It's"),
    ("computer band karo", "power", "poweroff"),
    ("subscribe dabao", "screen", "subscribe"),
    ("subscribe button pe click karo", "screen", "subscribe"),
    ("teesra connect pe click karo", "screen", "'nth': 3"),
    ("click show more", "screen", "show more"),
    ("share kholo", "screen", "share"),
    ("click karo", "info", "What should I click"),
    ("center me aao", "orb", "(0.5, 0.5)"),
    ("come to the center", "orb", "(0.5, 0.5)"),
    ("neeche left corner me jao", "orb", "(0, 1)"),
    ("go to the bottom left corner", "orb", "bottom left"),
    ("top right corner jao", "orb", "(1, 0)"),
    ("upar daye kone me aao", "orb", "(1, 0)"),
    ("bottom center jao", "orb", "(0.5, 1)"),
    ("neeche scroll karo", "keys", "Next"),
    ("upar scroll karo", "keys", "Prior"),
    ("peeche jao", "keys", "alt+Left"),
    ("start dictation", "session", "dictation"),
    ("dictation mode", "session", "dictation"),
    ("likhna shuru karo", "session", "dictation"),
    ("show grid", "session", "grid"),
    ("grid", "session", "grid"),
    ("show numbers", "session", "numbers"),
    ("number dikhao", "session", "numbers"),
    ("tab number 3", "keys", "alt+3"),
    ("press control shift t", "keys", "ctrl+shift+t"),
    ("Ctrl+C dabao", "keys", "ctrl+c"),
    ("alt tab", "keys", "alt+Tab"),
    ("press f5", "keys", "F5"),
    ("10 minute ka timer lagao", "timer", "'seconds': 600"),
    ("set a timer for 2 hours", "timer", "'seconds': 7200"),
    ("aadha ghanta ka timer", "timer", "'seconds': 1800"),
    ("remind me in 20 minutes to drink water", "timer", "'label': 'drink water'"),
    ("20 minute baad yaad dilana pani peena", "timer", "'label': 'pani peena'"),
    ("5 baje yaad dilana meeting", "timer", "'label': 'meeting'"),
    ("timer cancel karo", "timer_cancel", ""),
    ("battery kitni hai", "ask", "battery"),
    ("cpu kitna use ho raha hai", "ask", "system"),
    ("delhi ka weather kaisa hai", "ask", "'city': 'delhi'"),
    ("kaunsa gaana chal raha hai", "ask", "song"),
    ("25 into 48", "ask", "calc"),
    ("what is fifteen percent of two hundred", "ask", "calc"),
    ("ye padh ke sunao", "read", "'clipboard': False"),
    ("read this", "read", "'clipboard': False"),
    ("clipboard me kya hai", "read", "'clipboard': True"),
    ("arijit singh ke gaane sunao", "screen", "arijit"),
    ("start recording routine work mode", "routine", "'name': 'work mode'"),
    ("stop recording", "routine", "'op': 'stop'"),
    ("work mode routine chalao", "routine", "'op': 'run'"),
    ("list routines", "routine", "'op': 'list'"),
    ("alt plus one", "keys", "alt+1"),
    ("Right corner.", None, ""),
    ("fullscreen mode", "view", "'on': True"),
    ("jarvis mode on karo", "view", "'on': True"),
    ("exit fullscreen", "view", "'on': False"),
    ("fullscreen band karo", "view", "'on': False"),
    ("full screen karo", "keys", "F11"),
    ("show activity", "view", "'name': 'panel'"),
    ("activity hide karo", "view", "'on': False"),
    ("chrome", "app", "Google Chrome"),
    ("Alt+2", "keys", "alt+2"),
    ("alt three", "keys", "alt+3"),
    ("alt do dabao", "keys", "alt+2"),
    ("press alt plus teen", "keys", "alt+3"),
    ("super plus five", "keys", "super+5"),
    ("control zero", "keys", "ctrl+0"),
    ("press page down", "keys", "Next"),
    ("enter dabao", "keys", "Return"),
    ("subscribe dabao", "screen", "subscribe"),
    ("workspace 3", "keys", "alt+3"),
    ("teesra workspace", "keys", "alt+3"),
    ("is window ko workspace 2 pe bhejo", "keys", "alt+shift+2"),
    ("next window", "keys", "alt+j"),
    ("window maximize karo", "keys", "alt+m"),
    ("window band karo", "closewin", ""),
    ("chrome pe jao", "focus", "Google Chrome"),
    ("switch to youtube", "focus", "youtube"),
    ("galat", "undo", ""),
    ("Please type.", "session", "type_once"),
    ("hey jarvis type", "session", "type_once"),
    ("type", "session", "type_once"),
    ("type karo", "session", "type_once"),
    ("can you type hello world", "type", "hello world"),
    ("Type: Meeting at 5 PM.", "type", "Meeting at 5 PM."),
    ("undo that", "undo", ""),
    ("undo", "keys", "ctrl+z"),
    ("settings pe right click karo", "screen", "'button': 3"),
    ("double click on photos", "screen", "'count': 2"),
]


class ParserTest(unittest.TestCase):
    def test_cases(self):
        for text, kind, needle in CASES:
            with self.subTest(text=text):
                a = parse(text, APPS)
                if kind is None:
                    self.assertIsNone(a)
                    continue
                self.assertIsNotNone(a, "no action")
                self.assertEqual(a.kind, kind, a)
                self.assertIn(needle, a.desc + str(a.args), a)

    def test_confirm_flags(self):
        for text in ("run ls", "chrome band karo", "computer band karo", "band karo"):
            self.assertTrue(parse(text, APPS).confirm, text)
        for text in ("chrome kholo", "volume badhao", "naya tab"):
            self.assertFalse(parse(text, APPS).confirm, text)

    def test_dictation_edits(self):
        self.assertEqual(dictation_edit("Stop dictation."), ("stop", None))
        self.assertEqual(dictation_edit("new line"), ("keys", "Return"))
        self.assertEqual(dictation_edit("Full stop."), ("text", "."))
        self.assertEqual(dictation_edit("pichla word hatao"), ("keys", "ctrl+BackSpace"))
        self.assertEqual(dictation_edit("galat"), ("undo", None))
        self.assertIsNone(dictation_edit("kal meeting hai bhai"))
        self.assertIsNone(dictation_edit("we need a new line of products"))

    def test_numbers_and_picks(self):
        self.assertEqual(number_in("teen".split()), 3)
        self.assertEqual(number_in("ten".split()), 10)
        self.assertEqual(number_in("click 7.".split()), 7)
        self.assertEqual(number_in("do".split()), 2)
        self.assertIsNone(number_in("click kar do".split()))
        self.assertEqual(parse_pick("paanch"), {**parse_pick("paanch"), "n": 5, "click": False})
        self.assertTrue(parse_pick("click").get("click"))
        self.assertEqual(parse_pick("right click")["button"], 3)
        self.assertTrue(parse_pick("cancel")["cancel"])
        self.assertTrue(parse_pick("wapas")["back"])

    def test_plain_text(self):
        self.assertEqual(plain("Hello, how are you?"), "hello how are you")
        self.assertEqual(plain("Meet me at 5.30 PM."), "meet me at 5.30 pm")
        self.assertEqual(plain("I don't know!"), "i don't know")
        self.assertEqual(plain("Mail ishaan@gmail.com, okay?"), "mail ishaan@gmail.com okay")
        self.assertEqual(plain("\u201cKal\u201d - meeting hai."), "kal meeting hai")

    def test_clock_parsing(self):
        from datetime import datetime
        from whisperhoe.commands.parser import clock_in
        now = datetime(2026, 12, 6, 15, 0)
        self.assertEqual(clock_in("5 baje".split(), now).hour, 17)
        self.assertEqual(clock_in("saade 6 baje".split(), now).strftime("%H:%M"), "18:30")
        self.assertEqual(clock_in("6 am".split(), now).strftime("%d %H"), "07 06")
        self.assertEqual(clock_in("at 9:15".split(), now).strftime("%H:%M"), "21:15")
        self.assertIsNone(clock_in("10 minute".split(), now))

    def test_answer(self):
        for t in ("haan", "haan kar do", "yes", "ha chalao"):
            self.assertEqual(answer(t), "yes", t)
        for t in ("nahi", "nahi nahi", "cancel", "no"):
            self.assertEqual(answer(t), "no", t)
        self.assertIsNone(answer("kuch aur"))


if __name__ == "__main__":
    unittest.main()
