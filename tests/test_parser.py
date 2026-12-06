import unittest

from whisperhoe.commands.apps import App, AppIndex
from whisperhoe.commands.parser import answer, parse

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
    ("arijit singh ke gaane lagao", "url", "search_query=arijit"),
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
    ("time kya hai", "info", "Abhi"),
    ("computer band karo", "power", "poweroff"),
    ("subscribe dabao", "screen", "subscribe"),
    ("subscribe button pe click karo", "screen", "subscribe"),
    ("teesra connect pe click karo", "screen", "'nth': 3"),
    ("click show more", "screen", "show more"),
    ("share kholo", "screen", "share"),
    ("click karo", "info", "Kya click"),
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
]


class ParserTest(unittest.TestCase):
    def test_cases(self):
        for text, kind, needle in CASES:
            with self.subTest(text=text):
                a = parse(text, APPS)
                self.assertIsNotNone(a, "no action")
                self.assertEqual(a.kind, kind, a)
                self.assertIn(needle, a.desc + str(a.args), a)

    def test_confirm_flags(self):
        for text in ("run ls", "chrome band karo", "computer band karo", "band karo"):
            self.assertTrue(parse(text, APPS).confirm, text)
        for text in ("chrome kholo", "volume badhao", "naya tab"):
            self.assertFalse(parse(text, APPS).confirm, text)

    def test_answer(self):
        for t in ("haan", "haan kar do", "yes", "ha chalao"):
            self.assertEqual(answer(t), "yes", t)
        for t in ("nahi", "nahi nahi", "cancel", "no"):
            self.assertEqual(answer(t), "no", t)
        self.assertIsNone(answer("kuch aur"))


if __name__ == "__main__":
    unittest.main()
