"""Rule-based Hinglish command parser. No AI: vocabulary sets + fuzzy matching.

parse(text, apps) -> Action | None. Hindi is verb-last ("chrome kholo"), so rules look at the
set of words present, not their order.
"""

import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import quote_plus

from rapidfuzz import fuzz

from .text import norm_token, romanize, similarity


@dataclass
class Action:
    kind: str  # url app keys type shell volume media killapp closewin power screen orb info miss
    desc: str  # shown on the orb
    args: dict = field(default_factory=dict)
    confirm: bool = False


def _n(*words: str) -> frozenset[str]:
    return frozenset(norm_token(w) for w in words)


OPEN = _n("open", "kholo", "khol", "kholna", "khola", "khulo", "khul", "launch", "start",
          "shuru", "chalu", "chalao", "chala", "run")
PLAY = _n("play", "lagao", "laga", "bajao", "baja", "sunao", "suna", "dikhao", "dikha",
          "chalao", "chala")
CLOSE = _n("close", "band", "bandh", "exit", "quit", "kill", "hatao")
SEARCH = _n("search", "dhundo", "dhoondo", "dhundh", "dhoond", "khojo", "khoj", "find",
            "google", "lookup")
TYPE = _n("likho", "likh", "likhna", "type", "write")
FILLER = _n("karo", "kar", "do", "de", "dena", "dijiye", "kijiye", "karna", "kardo", "please",
            "plz", "zara", "yaar", "bhai", "bro", "jarvis", "mujhe", "mere", "meri", "liye", "ko",
            "ek", "na", "to", "toh", "aur", "and", "the", "a", "ab", "abhi", "jaldi", "thoda",
            "hai", "hain", "can", "you", "could", "tum", "aap", "jao", "ja", "me", "mein", "mai",
            "main", "pe", "par", "se", "on", "in", "for")
POSTPOS = _n("ka", "ki", "ke", "about", "baare", "bare")

YES = _n("haan", "han", "ha", "yes", "yeah", "yep", "kar", "karo", "kardo", "theek", "thik",
         "ok", "okay", "sure", "sahi", "confirm", "chalao", "go")
NO = _n("nahi", "nahin", "no", "nope", "mat", "cancel", "ruko", "stop", "galat", "na")

SITES = {
    "youtube": "https://www.youtube.com", "gmail": "https://mail.google.com",
    "google": "https://www.google.com", "github": "https://github.com",
    "whatsapp": "https://web.whatsapp.com", "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai", "maps": "https://maps.google.com",
    "netflix": "https://www.netflix.com", "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com", "twitter": "https://x.com",
    "reddit": "https://www.reddit.com", "linkedin": "https://www.linkedin.com",
    "amazon": "https://www.amazon.in", "flipkart": "https://www.flipkart.com",
    "spotify": "https://open.spotify.com", "drive": "https://drive.google.com",
    "calendar": "https://calendar.google.com", "translate": "https://translate.google.com",
    "wikipedia": "https://www.wikipedia.org", "stackoverflow": "https://stackoverflow.com",
    "hotstar": "https://www.hotstar.com", "telegram": "https://web.telegram.org",
    "discord": "https://discord.com/app", "notion": "https://www.notion.so",
}
SITE_ALIASES = {"yt": "youtube", "insta": "instagram", "fb": "facebook", "wa": "whatsapp",
                "map": "maps", "mail": "gmail", "x": "twitter", "gpt": "chatgpt"}
_SITE_KEYS = {norm_token(k): k for k in (*SITES, *SITE_ALIASES)}


def _hit(toks, vocab) -> bool:
    for t in toks:
        if t in vocab:
            return True
        if len(t) >= 5 and any(len(v) >= 5 and fuzz.ratio(t, v) >= 88 for v in vocab):
            return True
    return False


def _site(toks) -> str | None:
    for t in toks:
        if t in _SITE_KEYS:
            k = _SITE_KEYS[t]
            return SITE_ALIASES.get(k, k)
    best = None
    for t in toks:
        if len(t) < 4:
            continue
        for nk, k in _SITE_KEYS.items():
            s = similarity(t, nk)
            if s >= 82 and (best is None or s > best[1]):
                best = (SITE_ALIASES.get(k, k), s)
    return best[0] if best else None


def _keys(desc: str, *keys: str, n: int = 1) -> Action:
    return Action("keys", desc, {"keys": list(keys), "n": n})


def _content(words, toks, *drop) -> list[str]:
    return [w for w, t in zip(words, toks) if not any(t in d for d in drop)]


def answer(text: str) -> str | None:
    """'yes' / 'no' / None for a confirmation reply."""
    toks = [norm_token(w) for w in romanize(text).split()]
    if _hit(toks, NO):
        return "no"
    if _hit(toks, YES):
        return "yes"
    return None


# ---- rules: each returns an Action or None -------------------------------------------------

def r_shell(words, toks, low, apps):
    m = re.match(r"^(?:run|execute|command|shell)\s+(.+)$", low)
    m2 = re.match(r"^(?:terminal|shell|command line)\s+(?:me|mein|mai|main|in|on)\s+"
                  r"(.+?)(?:\s+(?:chalao|chala|run|karo|kar do))?$", low)
    cmd = (m2 or m) and (m2 or m).group(1)
    if not cmd:
        return None
    if m and not m2 and apps.find(cmd) and apps.find(cmd)[1] >= 85:
        return None  # "run chrome" = open the app
    risky = bool(re.search(r"\b(rm|sudo|dd|mkfs|shutdown|reboot|chmod|chown|kill|pkill)\b", cmd))
    return Action("shell", f"{'RISKY ' if risky else ''}Command: {cmd}", {"cmd": cmd}, confirm=True)


def r_type(words, toks, low, apps):
    if toks[0] in TYPE:
        text = " ".join(words[1:])
    else:
        end = len(toks)
        while end and toks[end - 1] in FILLER:
            end -= 1
        if not end or toks[end - 1] not in TYPE:
            return None
        text = " ".join(words[:end - 1])
    return Action("type", f"Likh raha hoon: {text}", {"text": text}) if text else None


def r_info(words, toks, low, apps):
    now = datetime.now()
    if _hit(toks, _n("time", "samay", "waqt", "baje")):
        return Action("info", now.strftime("Abhi %I:%M %p"))
    if _hit(toks, _n("date", "tarikh", "tareekh", "din")):
        return Action("info", now.strftime("Aaj %A, %d %B %Y"))
    return None


def r_power(words, toks, low, apps):
    if _hit(toks, _n("shutdown", "poweroff")) or (
            _hit(toks, CLOSE) and _hit(toks, _n("computer", "pc", "system", "laptop"))):
        return Action("power", "Computer band karun?", {"cmd": ["systemctl", "poweroff"]}, True)
    if _hit(toks, _n("restart", "reboot")):
        return Action("power", "Computer restart karun?", {"cmd": ["systemctl", "reboot"]}, True)
    if _hit(toks, _n("suspend", "sleep")):
        return Action("power", "Computer sula dun?", {"cmd": ["systemctl", "suspend"]}, True)
    if _hit(toks, _n("lock")):
        return Action("power", "Screen lock", {"cmd": ["loginctl", "lock-session"]})
    return None


def r_volume(words, toks, low, apps):
    if _hit(toks, _n("unmute")):
        return Action("volume", "Unmute", {"args": ["set-sink-mute", "@DEFAULT_SINK@", "0"]})
    if _hit(toks, _n("mute", "chup")):
        return Action("volume", "Mute", {"args": ["set-sink-mute", "@DEFAULT_SINK@", "1"]})
    if not _hit(toks, _n("volume", "awaz", "aawaz", "sound")):
        return None
    sink = "@DEFAULT_SINK@"
    digits = [t for t in toks if t.isdigit()]
    if digits:
        v = min(100, int(digits[0]))
        return Action("volume", f"Volume {v}%", {"args": ["set-sink-volume", sink, f"{v}%"]})
    if _hit(toks, _n("full", "max", "puri", "maximum")):
        return Action("volume", "Volume 100%", {"args": ["set-sink-volume", sink, "100%"]})
    if _hit(toks, _n("kam", "ghatao", "down", "decrease", "low", "dheema", "dheere", "halka",
                     "lower", "slow")):
        return Action("volume", "Volume -10%", {"args": ["set-sink-volume", sink, "-10%"]})
    if _hit(toks, _n("badhao", "badha", "up", "increase", "zyada", "jyada", "tez", "high",
                     "louder", "more")):
        return Action("volume", "Volume +10%", {"args": ["set-sink-volume", sink, "+10%"]})
    return None


def r_media(words, toks, low, apps):
    songs = _hit(toks, _n("song", "gaana", "gana", "track", "music"))
    if songs and _hit(toks, _n("agla", "agle", "next")):
        return Action("media", "Agla gaana", {"cmd": "next"})
    if songs and _hit(toks, _n("pichla", "pichle", "previous", "prev", "peeche")):
        return Action("media", "Pichla gaana", {"cmd": "previous"})
    if len(toks) <= 3:
        if _hit(toks, _n("pause", "ruko", "roko", "stop")):
            return Action("media", "Pause", {"cmd": "pause"})
        if _hit(toks, _n("resume", "continue", "play")) and not _hit(toks, SEARCH):
            return Action("media", "Play", {"cmd": "play"})
    return None


def r_browser(words, toks, low, apps):
    if _hit(toks, _n("tab", "tabs")):
        digit = next((t for t in toks if t.isdigit() and 1 <= int(t) <= 8), None)
        if digit:
            return _keys(f"Tab {digit}", f"alt+{digit}")
        if _hit(toks, _n("wapas", "reopen", "restore")):
            return _keys("Band tab wapas", "ctrl+shift+t")
        if _hit(toks, CLOSE):
            return _keys("Tab band", "ctrl+w")
        if _hit(toks, _n("agla", "agle", "aage", "next", "right")):
            return _keys("Agla tab", "ctrl+Tab")
        if _hit(toks, _n("pichla", "pichle", "peeche", "previous", "prev", "left", "back")):
            return _keys("Pichla tab", "ctrl+shift+Tab")
        if _hit(toks, _n("naya", "nayi", "nai", "new")) or _hit(toks, OPEN):
            return _keys("Naya tab", "ctrl+t")
    if len(toks) > 6:
        return None
    if _hit(toks, _n("incognito", "private")):
        return _keys("Incognito window", "ctrl+shift+n")
    if _hit(toks, _n("refresh", "reload", "taza")):
        return _keys("Refresh", "F5")
    if _hit(toks, _n("fullscreen")) or ("full" in toks and "screen" in toks):
        return _keys("Fullscreen", "F11")
    if _hit(toks, _n("bookmark")):
        return _keys("Bookmark", "ctrl+d")
    if _hit(toks, _n("zoom")):
        if _hit(toks, _n("out", "kam", "chhota")):
            return _keys("Zoom out", "ctrl+minus")
        if _hit(toks, _n("reset", "normal")):
            return _keys("Zoom reset", "ctrl+0")
        return _keys("Zoom in", "ctrl+plus")
    if _hit(toks, _n("scroll", "neeche", "niche", "upar", "ooper")):
        up = _hit(toks, _n("up", "upar", "ooper"))
        if _hit(toks, _n("top", "shuru")):
            return _keys("Sabse upar", "ctrl+Home")
        if _hit(toks, _n("bottom", "end", "akhir")):
            return _keys("Sabse neeche", "ctrl+End")
        return _keys("Scroll " + ("up" if up else "down"), "Prior" if up else "Next")
    if _hit(toks, _n("back", "wapas", "peeche")):
        return _keys("Back", "alt+Left")
    if _hit(toks, _n("forward", "aage")):
        return _keys("Forward", "alt+Right")
    return None


_EDIT = [
    (_n("copy", "kopy"), "Copy", "ctrl+c"), (_n("paste"), "Paste", "ctrl+v"),
    (_n("cut"), "Cut", "ctrl+x"), (_n("undo"), "Undo", "ctrl+z"),
    (_n("redo"), "Redo", "ctrl+shift+z"), (_n("save"), "Save", "ctrl+s"),
    (_n("enter", "return"), "Enter", "Return"), (_n("escape", "esc"), "Escape", "Escape"),
    (_n("backspace"), "Backspace", "BackSpace"),
]


def r_edit(words, toks, low, apps):
    if len(toks) > 4:
        return None
    if "select" in toks and _hit(toks, _n("all", "sab", "sara")) or _hit(toks, _n("sab")) and \
            _hit(toks, _n("select", "chuno", "chunna")):
        return _keys("Select all", "ctrl+a")
    for vocab, desc, key in _EDIT:
        if _hit(toks, vocab):
            return _keys(desc, key)
    return None


CLICK = _n("click", "dabao", "daba", "press", "tap", "chuo", "dbao", "select", "chuno")
ORDINAL = {norm_token(k): v for k, v in {
    "pehla": 1, "pahla": 1, "pehle": 1, "first": 1, "dusra": 2, "doosra": 2, "dusre": 2,
    "second": 2, "teesra": 3, "tisra": 3, "third": 3, "chautha": 4, "chotha": 4, "fourth": 4,
    "panchva": 5, "fifth": 5, "last": -1, "aakhri": -1, "akhri": -1}.items()}
UI_WORD = _n("button", "link", "option", "icon", "wala", "wale", "wali", "video", "tab",
             "pe", "par", "wahan", "us", "uspe")


def _screen_action(words, toks) -> Action | None:
    """'subscribe dabao', 'teesra connect pe click karo': click text found on screen (OCR)."""
    nth = next((ORDINAL[t] for t in toks if t in ORDINAL), 1)
    target = " ".join(_content(words, toks, CLICK, OPEN, PLAY, FILLER, POSTPOS, UI_WORD, ORDINAL))
    if not target:
        return None
    return Action("screen", f"Screen pe click: {target}", {"target": target, "nth": nth})


def r_screen(words, toks, low, apps):
    if not _hit(toks, CLICK):
        return None
    return _screen_action(words, toks) or Action("info", "Kya click karun? naam bolo")


MOVE = _n("aa", "aao", "aaja", "come", "go", "jao", "ja", "jaa", "move", "hato", "shift", "chalo",
          "chal", "baitho", "raho", "rakho")
ORB = _n("orb", "jarvis", "tum", "apni", "apne")
CENTER = _n("center", "centre", "beech", "bich", "madhya", "middle")
TOP = _n("top", "upar", "ooper", "upper")
BOTTOM = _n("bottom", "neeche", "niche", "lower")
LEFT = _n("left", "baye", "bayen", "baen")
RIGHT = _n("right", "daye", "dayen", "dayan")
SIDE = _n("corner", "kone", "kona", "side", "taraf")


def r_orb(words, toks, low, apps):
    """Move the orb: "center me aao", "bottom left corner jao". Anchor = (x, y) in 0..1."""
    if not (_hit(toks, MOVE) or _hit(toks, ORB)):
        return None
    v = 0 if _hit(toks, TOP) else 1 if _hit(toks, BOTTOM) else None
    h = 0 if _hit(toks, LEFT) else 1 if _hit(toks, RIGHT) else None
    center, side = _hit(toks, CENTER), _hit(toks, SIDE)
    if v is not None and h is not None:
        pos = (h, v)
    elif center and v is not None:
        pos = (0.5, v)
    elif center and h is not None:
        pos = (h, 0.5)
    elif center:
        pos = (0.5, 0.5)
    elif side and v is not None:
        pos = (0.5, v)
    elif side and h is not None:
        pos = (h, 0.5)
    else:
        return None
    vert = {0: "top", 1: "bottom"}.get(pos[1], "")
    horiz = {0: "left", 1: "right"}.get(pos[0], "")
    return Action("orb", f"Orb: {' '.join(p for p in (vert, horiz) if p) or 'center'}", {"pos": pos})


def _search_url(toks, query: str) -> tuple[str, str]:
    site = _site(toks)
    q = quote_plus(query)
    if site == "youtube":
        return f"https://www.youtube.com/results?search_query={q}", "YouTube"
    if site == "maps":
        return f"https://www.google.com/maps/search/{q}", "Maps"
    return f"https://www.google.com/search?q={q}", "Google"


def _query(words, toks):
    return " ".join(_content(words, toks, SEARCH, PLAY, OPEN, FILLER, POSTPOS, _SITE_KEYS)).strip()


def r_search(words, toks, low, apps):
    if not _hit(toks, SEARCH):
        return None
    query = _query(words, toks)
    if not query:
        return None
    url, where = _search_url(toks, query)
    return Action("url", f"{where} pe search: {query}", {"url": url})


def r_play(words, toks, low, apps):
    if not _hit(toks, PLAY) or _hit(toks, OPEN - PLAY):
        # "chalao" alone is ambiguous; let open rule try an app first
        if not (_hit(toks, PLAY) and not _hit(toks, OPEN - PLAY)):
            return None
    query = _query(words, toks)
    if not query:
        return None
    if _site(toks) is None:
        hit = apps.find(query)
        if hit and hit[1] >= 85:
            return None  # "terminal chalao" = app
    url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
    return Action("url", f"YouTube pe: {query}", {"url": url})


def r_close(words, toks, low, apps):
    if not _hit(toks, CLOSE):
        return None
    query = " ".join(_content(words, toks, CLOSE, FILLER, POSTPOS, _n("window", "app", "program"))).strip()
    if not query:
        return Action("closewin", "Ye window band karun?", {}, confirm=True)
    hit = apps.find(query)
    name = hit[0].name if hit else query
    names = [query, name] + ([os.path.basename(hit[0].exec[0])] if hit and hit[0].exec else [])
    return Action("killapp", f"{name} band karun?", {"names": list(dict.fromkeys(names))}, True)


def r_open(words, toks, low, apps):
    obj = _content(words, toks, OPEN, FILLER, POSTPOS)
    if not obj:
        return None
    if not _hit(toks, OPEN) and len(obj) > 3:
        return None
    phrase = " ".join(obj)
    dotted = next((w for w in obj if re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", w)), None)
    if dotted:
        return Action("url", f"Khol raha hoon {dotted}", {"url": f"https://{dotted}"})
    app = apps.find(phrase)
    site = _site([norm_token(w) for w in obj])
    if app and (not site or app[1] >= 90):
        return Action("app", f"{app[0].name} khol raha hoon", {"app": app[0]})
    if site:
        return Action("url", f"{site.capitalize()} khol raha hoon", {"url": SITES[site]})
    if _hit(toks, OPEN) and len(obj) <= 4:  # not an app or site: maybe something on screen
        return _screen_action(words, toks) or Action("miss", f"App nahi mila: {phrase}")
    return None


RULES = (r_shell, r_type, r_info, r_power, r_volume, r_media, r_orb, r_browser, r_edit, r_screen,
         r_search, r_play, r_close, r_open)


def parse(text: str, apps) -> Action | None:
    text = romanize(text).strip()
    words = [w.strip(".,!?;:\"'()[]") for w in text.split()]
    words = [w for w in words if w]
    if not words:
        return None
    toks = [norm_token(w) for w in words]
    low = " ".join(w.lower() for w in words)
    for rule in RULES:
        action = rule(words, toks, low, apps)
        if action:
            return action
    return None
