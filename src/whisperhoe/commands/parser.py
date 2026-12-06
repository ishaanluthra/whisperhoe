"""Rule-based Hinglish command parser. No AI: vocabulary sets + fuzzy matching.

parse(text, apps) -> Action | None. Hindi is verb-last ("chrome kholo"), so rules look at the
set of words present, not their order.
"""

import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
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
            "ek", "na", "to", "toh", "aur", "and", "the", "a", "ab", "abhi", "jaldi", "thoda", "yoyo", "yo",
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
    return Action("shell", f"{'Risky! ' if risky else ''}Run {cmd}?", {"cmd": cmd}, confirm=True)


_raw_words: list[str] = []  # the current utterance with punctuation intact (set by parse)

POLITE = _n("please", "can", "could", "you", "will", "would", "jarvis", "yoyo", "yo", "hey", "zara",
            "now", "ab")


def r_type(words, toks, low, apps):
    """'type hello world' / 'hello world likho' types it; 'type' alone types the next sentence."""
    lead = 0
    while lead < len(toks) - 1 and toks[lead] in POLITE:
        lead += 1
    if toks[lead] in TYPE:
        raw = _raw_words if len(_raw_words) == len(words) else words
        text = " ".join(raw[lead + 1:]).strip()
        if not text or all(t in FILLER for t in toks[lead + 1:]):
            return Action("session", "Go ahead", {"name": "type_once"})
    else:
        end = len(toks)
        while end and toks[end - 1] in FILLER:
            end -= 1
        if not end or toks[end - 1] not in TYPE:
            return None
        text = " ".join(words[:end - 1])
    return Action("type", f"Typing: {text}", {"text": text}) if text else None


def r_info(words, toks, low, apps):
    now = datetime.now()
    if _hit(toks, _n("time", "samay", "waqt")) or ("baje" in toks and _hit(toks, _n("kitne", "kya"))):
        return Action("info", now.strftime("It's %-I:%M %p"))
    if _hit(toks, _n("date", "tarikh", "tareekh", "din")):
        return Action("info", now.strftime("Today is %A, %-d %B %Y"))
    return None


def r_power(words, toks, low, apps):
    if _hit(toks, _n("shutdown", "poweroff")) or (
            _hit(toks, CLOSE) and _hit(toks, _n("computer", "pc", "system", "laptop"))):
        return Action("power", "Shut down the computer?", {"cmd": ["systemctl", "poweroff"]}, True)
    if _hit(toks, _n("restart", "reboot")):
        return Action("power", "Restart the computer?", {"cmd": ["systemctl", "reboot"]}, True)
    if _hit(toks, _n("suspend", "sleep")):
        return Action("power", "Put the computer to sleep?", {"cmd": ["systemctl", "suspend"]}, True)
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
        return Action("media", "Next track", {"cmd": "next"})
    if songs and _hit(toks, _n("pichla", "pichle", "previous", "prev", "peeche")):
        return Action("media", "Previous track", {"cmd": "previous"})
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
            return _keys("Reopened tab", "ctrl+shift+t")
        if _hit(toks, CLOSE):
            return _keys("Tab band", "ctrl+w")
        if _hit(toks, _n("agla", "agle", "aage", "next", "right")):
            return _keys("Next tab", "ctrl+Tab")
        if _hit(toks, _n("pichla", "pichle", "peeche", "previous", "prev", "left", "back")):
            return _keys("Previous tab", "ctrl+shift+Tab")
        if _hit(toks, _n("naya", "nayi", "nai", "new")) or _hit(toks, OPEN):
            return _keys("New tab", "ctrl+t")
    if len(toks) > 6:
        return None
    if _hit(toks, _n("incognito", "private")):
        return _keys("Incognito window", "ctrl+shift+n")
    if _hit(toks, _n("refresh", "reload", "taza")):
        return _keys("Refresh", "F5")
    if _hit(toks, _n("fullscreen")) or (norm_token("full") in toks and norm_token("screen") in toks):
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
            return _keys("Top of page", "ctrl+Home")
        if _hit(toks, _n("bottom", "end", "akhir")):
            return _keys("Bottom of page", "ctrl+End")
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
    """'subscribe dabao', 'teesra connect pe click karo', 'settings pe right click'."""
    nth = next((ORDINAL[t] for t in toks if t in ORDINAL), 1)
    button = 3 if "right" in toks and "click" in toks else 1
    count = 2 if _hit(toks, _n("double", "dabal")) else 1
    target = " ".join(_content(words, toks, CLICK, OPEN, PLAY, FILLER, POSTPOS, UI_WORD, ORDINAL,
                               _n("right", "double", "dabal")))
    if not target:
        return None
    return Action("screen", f"Click {target}",
                  {"target": target, "nth": nth, "button": button, "count": count})


def r_screen(words, toks, low, apps):
    if not _hit(toks, CLICK):
        return None
    return _screen_action(words, toks) or Action("info", "What should I click? Say its name.")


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


TILE = _n("video", "videos", "thumbnail", "tile", "movie", "film", "show", "episode", "reel",
           "short", "shorts", "post", "result", "picture", "photo", "image")


def r_tile(words, toks, low, apps):
    """'teesra video', 'video 3 kholo', 'last movie', 'pehla wala video chalao': nth picture tile."""
    if not _hit(toks, TILE) or len(toks) > 6:
        return None
    nth = next((ORDINAL[t] for t in toks if t in ORDINAL), None) or number_in(words)
    if nth is None:
        return None
    return Action("tile", f"Open video {nth if nth > 0 else 'last'}", {"nth": nth})


# ---- numbers (raw words: normalising would turn Hindi "teen" (3) into "ten") ---------------
NUMBER_WORDS = {
    "one": 1, "ek": 1, "two": 2, "three": 3, "teen": 3, "tin": 3, "four": 4, "char": 4,
    "chaar": 4, "five": 5, "paanch": 5, "panch": 5, "six": 6, "chhe": 6, "che": 6, "chheh": 6,
    "seven": 7, "saat": 7, "sat": 7, "eight": 8, "aath": 8, "ath": 8, "nine": 9, "nau": 9,
    "ten": 10, "das": 10, "eleven": 11, "gyarah": 11, "twelve": 12, "barah": 12,
    "thirteen": 13, "terah": 13, "fourteen": 14, "chaudah": 14, "fifteen": 15, "pandrah": 15,
    "sixteen": 16, "solah": 16, "seventeen": 17, "satrah": 17, "eighteen": 18, "atharah": 18,
    "nineteen": 19, "unnis": 19, "twenty": 20, "bees": 20, "bis": 20,
}
_KAR = {"kar", "karo", "karke", "kardo"}


def number_in(words) -> int | None:
    """First number spoken as digits, English or Hindi. 'do' is 2 unless it follows 'kar'."""
    raw = [re.sub(r"[^\w]", "", w.lower()) for w in words]
    for i, w in enumerate(raw):
        if w.isdigit():
            return int(w)
        if w in NUMBER_WORDS:
            return NUMBER_WORDS[w]
        if w == "do" and (i == 0 or raw[i - 1] not in _KAR):
            return 2
    return None


# ---- timers and reminders --------------------------------------------------------------------
UNITS = {"second": 1, "seconds": 1, "sec": 1, "secs": 1, "sekand": 1, "minute": 60, "minutes": 60,
         "min": 60, "mins": 60, "minat": 60, "minut": 60, "minute.": 60, "hour": 3600, "hours": 3600,
         "ghanta": 3600, "ghante": 3600, "ghanton": 3600, "hr": 3600, "hrs": 3600}
FRACTIONS = {"aadha": 0.5, "adha": 0.5, "half": 0.5, "dedh": 1.5, "dhai": 2.5, "dhaai": 2.5}
TIMER = _n("timer", "alarm", "countdown")
REMIND = _n("remind", "reminder", "yaad", "dilana", "dila", "dilao", "remember")


def _raw(words) -> list[str]:
    return [re.sub(r"[^\w:]", "", w.lower()) for w in words]


def duration_in(words) -> int | None:
    """Seconds in '10 minute', 'aadha ghanta', 'half an hour', '1 hour 20 minutes'."""
    raw, total = _raw(words), 0.0
    for i, w in enumerate(raw):
        if w not in UNITS:
            continue
        prev = raw[i - 1] if i else ""
        prev2 = raw[i - 2] if i > 1 else ""
        if prev.replace(".", "", 1).isdigit():
            n = float(prev)
        elif prev in NUMBER_WORDS:
            n = NUMBER_WORDS[prev]
        elif prev in FRACTIONS:
            n = FRACTIONS[prev]
        elif prev in ("a", "an", "ek") and prev2 in FRACTIONS:
            n = FRACTIONS[prev2]
        elif prev in ("a", "an", "ek"):
            n = 1
        else:
            continue
        total += n * UNITS[w]
    return int(total) or None


def clock_in(words, now: datetime | None = None) -> datetime | None:
    """Next time matching '5 baje', '6 pm', '6:30', 'saade 6 baje', 'sawa 7', 'paune 9'."""
    now = now or datetime.now()
    raw = _raw(words)
    for i, w in enumerate(raw):
        m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(am|pm)?", w)
        if not m:
            continue
        nxt = raw[i + 1] if i + 1 < len(raw) else ""
        suffix = m.group(3) or (nxt if nxt in ("am", "pm", "baje", "bje", "oclock") else "")
        if not suffix and not m.group(2):
            continue  # a bare number is not a time
        hour, minute = int(m.group(1)), int(m.group(2) or 0)
        prev = raw[i - 1] if i else ""
        if prev == "saade":
            minute = 30
        elif prev == "sawa":
            minute = 15
        elif prev == "paune":
            hour, minute = hour - 1, 45
        if hour > 23 or minute > 59:
            continue
        if suffix == "pm" and hour < 12:
            hour += 12
        elif suffix == "am" and hour == 12:
            hour = 0
        cand = now.replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
        options = [cand] if suffix in ("am", "pm") or hour >= 12 else [cand, cand.replace(hour=hour + 12)]
        future = [c for c in options if c > now] or [o + timedelta(days=1) for o in options]
        return min(future)
    return None


_TIME_WORDS = _n("in", "at", "after", "baad", "pe", "par", "ko", "baje", "bje", "am", "pm", "saade",
                 "sawa", "paune", "for", "of", "me", "mein", "ka", "ki", "ke", "set", "laga", "lagao",
                 "start", "karo", "kar", "do", "dena", "that", "to", "a", "an", "about", "hai", "oclock")


def r_timer(words, toks, low, apps):
    """'10 minute ka timer', 'remind me in 20 minutes to drink water', '5 baje yaad dilana meeting'."""
    if _hit(toks, TIMER) and _hit(toks, _n("cancel", "band", "stop", "hatao", "delete")):
        return Action("timer_cancel", "Cancel timers")
    if _hit(toks, TIMER) and _hit(toks, _n("kitna", "bacha", "left", "remaining", "status")):
        return Action("timer_status", "Timers")
    timer, remind = _hit(toks, TIMER), _hit(toks, REMIND)
    if not (timer or remind):
        return None
    secs, at = duration_in(words), clock_in(words)
    if not secs and not at:
        return None
    drop = TIMER | REMIND | _TIME_WORDS | FILLER | POSTPOS | _n("me", "mujhe", "please", *UNITS,
                                                                 *FRACTIONS)
    label = " ".join(w for w, t, r in zip(words, toks, _raw(words))
                     if t not in drop and r not in NUMBER_WORDS and not re.fullmatch(r"[\d:]+(am|pm)?", r))
    if at and not secs:
        return Action("timer", f"Reminder at {at.strftime('%-I:%M %p')}",
                      {"at": at.timestamp(), "label": label})
    return Action("timer", "Timer", {"seconds": secs, "label": label})


# ---- quick answers, reading, routines -----------------------------------------------------
def r_ask(words, toks, low, apps):
    """Battery, system load, weather, current song, maths."""
    if _hit(toks, _n("battery", "charge", "charging")) and len(toks) <= 6:
        return Action("ask", "Battery", {"what": "battery"})
    if _hit(toks, _n("cpu", "ram", "memory", "processor")) and len(toks) <= 7:
        return Action("ask", "System", {"what": "system"})
    if _hit(toks, _n("weather", "mausam", "temperature", "barish", "rain", "forecast")) and not _hit(toks, SEARCH):
        city = " ".join(_content(words, toks, FILLER, POSTPOS, _n(
            "weather", "mausam", "temperature", "barish", "rain", "forecast", "kaisa", "kya", "hai",
            "today", "aaj", "what", "is", "how", "the", "like", "outside", "bahar", "batao", "tell")))
        return Action("ask", "Weather", {"what": "weather", "city": city})
    if (_hit(toks, _n("song", "gaana", "gana", "track", "playing")) and
            _hit(toks, _n("kaunsa", "konsa", "which", "what", "naam", "name", "kya"))):
        return Action("ask", "Now playing", {"what": "song"})
    from ..assist import to_expression

    raw = " ".join(_raw(words))
    nums = re.findall(r"\d+(?:\.\d+)?", raw) + [w for w in raw.split() if w in NUMBER_WORDS and w != "do"]
    if (len(nums) >= 2 or "root" in raw) and to_expression(_words_to_digits(raw)):
        return Action("ask", "Calculate", {"what": "calc", "text": _words_to_digits(raw)})
    return None


def _words_to_digits(text: str) -> str:
    return " ".join(str(NUMBER_WORDS[w]) if w in NUMBER_WORDS and w != "do" else w for w in text.split())


def r_read(words, toks, low, apps):
    """'ye padh ke sunao', 'read this', 'clipboard me kya hai'."""
    reading = _hit(toks, _n("padh", "padho", "padhke", "read", "sunao", "suna"))
    if _hit(toks, _n("clipboard")) and (reading or _hit(toks, _n("kya", "what"))):
        return Action("read", "Read clipboard", {"clipboard": True})
    extra = set(toks) - _n("padh", "padho", "padhke", "read", "sunao", "suna", "ye", "yeh", "this", "it",
                           "selected", "selection", "text", "isko", "ise", "out", "aloud", "loud", "ke",
                           "kar", "karke", "mujhe", "me", "zara", "please", "to", "jo")
    if reading and not extra:  # nothing else named ("gaane sunao" plays music instead)
        return Action("read", "Read selection", {"clipboard": False})
    return None


ROUTINE = _n("routine", "routines", "macro", "mode")


def r_routine(words, toks, low, apps):
    """'start recording routine work mode', 'stop recording', 'run routine study', 'list routines'."""
    if _hit(toks, _n("recording")) and _hit(toks, _n("stop", "band", "bas", "save", "end", "khatam")):
        return Action("routine", "Save routine", {"op": "stop"})
    if not _hit(toks, ROUTINE):
        return None
    name = " ".join(_content(words, toks, FILLER, POSTPOS, _n(
        "routine", "routines", "macro", "record", "recording", "start", "shuru", "run", "chalao",
        "chala", "play", "do", "list", "show", "batao", "kaun", "kon", "se", "sab", "all", "my",
        "delete", "hatao", "remove", "new", "naya", "banao", "create", "the", "a")))
    if _hit(toks, _n("record", "recording", "banao", "create", "new", "naya")):
        return Action("routine", f"Record {name}", {"op": "record", "name": name}) if name else None
    if _hit(toks, _n("delete", "hatao", "remove")):
        return Action("routine", f"Delete {name}", {"op": "delete", "name": name}) if name else None
    if _hit(toks, _n("list", "show", "batao", "kaun", "kon", "all", "sab")) or not name:
        return Action("routine", "Routines", {"op": "list"})
    return Action("routine", f"Run {name}", {"op": "run", "name": name})


# ---- what you see: fullscreen view and activity panel --------------------------------------
def r_view(words, toks, low, apps):
    """'fullscreen mode', 'jarvis mode', 'exit fullscreen', 'show activity', 'hide activity'."""
    full = _hit(toks, _n("fullscreen", "dashboard")) or (norm_token("full") in toks and norm_token("screen") in toks)
    off = _hit(toks, _n("exit", "band", "close", "off", "hatao", "normal", "chhota", "small", "minimize",
                        "minimise", "wapas"))
    if full and (off or _hit(toks, _n("mode", "jarvis", "yoyo", "apna", "dashboard", "tum", "khud"))):
        return Action("view", "Fullscreen", {"name": "fullscreen", "on": not off})
    if _hit(toks, _n("jarvis")) and _hit(toks, _n("mode")):
        return Action("view", "Fullscreen", {"name": "fullscreen", "on": True})
    if _hit(toks, _n("activity", "log", "history")) and len(toks) <= 5:
        hide = _hit(toks, _n("hide", "band", "close", "off", "hatao", "chhupao"))
        return Action("view", "Activity panel", {"name": "panel", "on": not hide})
    return None


# ---- sessions, keys, windows, undo ---------------------------------------------------------
WM_MOD = "alt"  # window-manager modifier; the app sets it from config
SESSION_WORDS = {"dictation": _n("dictation", "dictate", "likhna", "likhte"),
                 "grid": _n("grid", "jaal"),
                 "numbers": _n("numbers", "number", "numbering", "labels", "label", "hints")}
START = _n("start", "shuru", "chalu", "show", "dikhao", "dikha", "on", "mode", "open", "kholo")
SESSION_DESC = {"dictation": "Dictation mode", "grid": "Grid", "numbers": "Numbers"}


def r_session(words, toks, low, apps):
    if len(toks) > 5:
        return None
    content = [t for t in toks if t not in FILLER]
    for name, vocab in SESSION_WORDS.items():
        if _hit(toks, vocab) and (_hit(toks, START) or len(content) == 1):
            return Action("session", SESSION_DESC[name], {"name": name})
    return None


GALAT = _n("galat", "wrong", "oops")


def r_undo(words, toks, low, apps):
    if len(toks) > 5 or toks == ["undo"]:  # bare "undo" is ctrl+z (r_edit)
        return None
    if _hit(toks, GALAT) or (_hit(toks, _n("undo", "reverse")) and
                             _hit(toks, _n("that", "wo", "woh", "ye", "last", "pichla"))):
        return Action("undo", "Undo last action")
    return None


KEYNAMES = {
    "control": "ctrl", "ctrl": "ctrl", "kantrol": "ctrl", "shift": "shift", "alt": "alt",
    "super": "super", "windows": "super", "win": "super", "meta": "super",
    "enter": "Return", "return": "Return", "escape": "Escape", "esc": "Escape", "tab": "Tab",
    "space": "space", "spacebar": "space", "backspace": "BackSpace", "delete": "Delete",
    "home": "Home", "end": "End", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "insert": "Insert", "pageup": "Prior", "pagedown": "Next",
}
MODIFIERS = {"ctrl", "shift", "alt", "super"}
KEY_DIGITS = {w: str(n) for w, n in NUMBER_WORDS.items() if n <= 9} | {"zero": "0", "shunya": "0"}
PRESS = _n("press", "dabao", "daba", "hit", "dbao")
KEY_GLUE = _n("plus", "key", "keys", "button", "aur", "and", "then")


def r_keys(words, toks, low, apps):
    """'press control shift t', 'alt tab', 'ctrl+c dabao', 'press f5'."""
    parts = [p.lower() for w in words for p in re.split(r"[+\-]", w.strip(".,!?")) if p]
    joined = " ".join(parts).replace("page up", "pageup").replace("page down", "pagedown")
    parts = joined.split()
    pressing = any(norm_token(p) in PRESS for p in parts)
    # spoken digits ("alt plus one", "alt do"): "do" is 2 only right after a modifier or "plus"
    for i, p in enumerate(parts):
        if p == "do" and i and (KEYNAMES.get(parts[i - 1]) in MODIFIERS or parts[i - 1] == "plus"):
            parts[i] = "2"
        elif p in KEY_DIGITS:
            parts[i] = KEY_DIGITS[p]
    rest = [p for p in parts if norm_token(p) not in PRESS | FILLER | KEY_GLUE]
    if not rest or len(rest) > 4:
        return None
    keys = []
    for p in rest:
        k = KEYNAMES.get(p) or (p.upper() if re.fullmatch(r"f([1-9]|1[0-2])", p) else None)
        if not k and len(p) == 1 and p.isalnum():
            k = p
        if not k:
            return None
        keys.append(k)
    mods = [k for k in keys if k in MODIFIERS]
    main = [k for k in keys if k not in MODIFIERS]
    if not (pressing or mods) or len(main) != 1:
        return None
    combo = "+".join(dict.fromkeys(mods)) + ("+" if mods else "") + main[0]
    return _keys(f"Press {combo}", combo)


WORKSPACE = _n("workspace", "desktop", "tag")
SEND = _n("bhejo", "move", "send", "daalo", "dalo")


def r_window(words, toks, low, apps):
    """dwm-style window control: workspaces, focus next/previous, layouts."""
    if _hit(toks, WORKSPACE):
        n = number_in(words) or next((abs(ORDINAL[t]) for t in toks if t in ORDINAL), None)
        if n and 1 <= n <= 9:
            if _hit(toks, SEND):
                return _keys(f"Window to workspace {n}", f"{WM_MOD}+shift+{n}")
            return _keys(f"Workspace {n}", f"{WM_MOD}+{n}")
    if not _hit(toks, _n("window", "windows", "layout")):
        return None
    if _hit(toks, _n("next", "agli", "agla", "agle")):
        return _keys("Next window", f"{WM_MOD}+j")
    if _hit(toks, _n("previous", "pichli", "pichla", "prev", "last")):
        return _keys("Previous window", f"{WM_MOD}+k")
    if _hit(toks, _n("maximize", "maximise", "bada", "badi", "full", "big", "monocle")):
        return _keys("Maximize", f"{WM_MOD}+m")
    if _hit(toks, _n("float", "floating")):
        return _keys("Floating layout", f"{WM_MOD}+f")
    if _hit(toks, _n("tile", "tiling", "normal")):
        return _keys("Tiled layout", f"{WM_MOD}+t")
    if _hit(toks, _n("main", "master", "zoom")):
        return _keys("Main window", f"{WM_MOD}+Return")
    return None


GO = _n("switch", "jao", "go", "focus")


def r_focus(words, toks, low, apps):
    """'chrome pe jao', 'switch to youtube': bring a window forward by app name or title."""
    if not _hit(toks, GO):
        return None
    obj = _content(words, toks, GO, FILLER, POSTPOS, _n("window", "app", "to"))
    if not obj or len(obj) > 3:
        return None
    target = " ".join(obj)
    hit = apps.find(target)
    names = [target] + ([hit[0].name, os.path.basename(hit[0].exec[0])] if hit and hit[0].exec else [])
    return Action("focus", f"Switching to {hit[0].name if hit else target}",
                  {"names": list(dict.fromkeys(names))})


# ---- dictation mode: whole-utterance editing commands --------------------------------------
_EDIT_PHRASES = [
    (("stop dictation", "dictation stop", "dictation band", "band dictation", "end dictation",
      "dictation off", "stop dictating", "bas", "bas karo"), ("stop", None)),
    (("new line", "nayi line", "nai line", "next line", "agli line", "enter"), ("keys", "Return")),
    (("new paragraph", "naya paragraph", "nayi para"), ("keys", "Return Return")),
    (("full stop", "period", "purn viram", "dot"), ("text", ".")),
    (("comma",), ("text", ",")),
    (("question mark",), ("text", "?")),
    (("exclamation mark", "exclamation"), ("text", "!")),
    (("space",), ("text", " ")),
    (("delete last word", "last word delete", "pichla word hatao", "word hatao", "delete word"),
     ("keys", "ctrl+BackSpace")),
    (("undo", "delete that", "scratch that", "galat", "ye galat hai", "hatao", "undo that"),
     ("undo", None)),
    (("select all", "sab select"), ("keys", "ctrl+a")),
]
_EDIT_DROP = _n("please", "karo", "kar", "de", "plz")
_EDITS = {" ".join(t for t in (norm_token(w) for w in phrase.split()) if t not in _EDIT_DROP): action
          for phrases, action in _EDIT_PHRASES for phrase in phrases}


def dictation_edit(text: str) -> tuple[str, str | None] | None:
    """('stop'|'keys'|'text'|'undo', payload) when the whole utterance is an editing command."""
    toks = [t for t in (norm_token(w) for w in romanize(text).split()) if t and t not in _EDIT_DROP]
    return _EDITS.get(" ".join(toks)) if 0 < len(toks) <= 4 else None


# ---- grid / numbers: what did the user pick? ------------------------------------------------
def parse_pick(text: str) -> dict:
    words = romanize(text).split()
    toks = [norm_token(w) for w in words]
    return {
        "n": number_in(words),
        "cancel": _hit(toks, _n("cancel", "band", "close", "stop", "exit", "chhodo", "rehne", "nothing")),
        "back": _hit(toks, _n("back", "wapas", "peeche", "undo")),
        "click": _hit(toks, CLICK | _n("open", "kholo", "this", "ye", "yahi", "here")),
        "button": 3 if "right" in toks else 1,
        "count": 2 if _hit(toks, _n("double", "dabal")) else 1,
    }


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
    return Action("url", f"Searching {where} for {query}", {"url": url})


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
    if _site(toks) == "youtube":  # explicitly YouTube: search there
        return Action("url", f"Playing {query} on YouTube", {"url": url})
    # on screen already (a title in any app)? click it; otherwise search YouTube
    return Action("screen", f"Play {query}", {"target": query, "nth": 1, "fallback_url": url})


def r_close(words, toks, low, apps):
    if not _hit(toks, CLOSE):
        return None
    query = " ".join(_content(words, toks, CLOSE, FILLER, POSTPOS, _n("window", "app", "program"))).strip()
    if not query:
        return Action("closewin", "Close this window?", {}, confirm=True)
    hit = apps.find(query)
    name = hit[0].name if hit else query
    names = [query, name] + ([os.path.basename(hit[0].exec[0])] if hit and hit[0].exec else [])
    return Action("killapp", f"Close {name}?", {"names": list(dict.fromkeys(names))}, True)


def r_open(words, toks, low, apps):
    obj = _content(words, toks, OPEN, FILLER, POSTPOS)
    if not obj:
        return None
    if not _hit(toks, OPEN) and len(obj) > 3:
        return None
    phrase = " ".join(obj)
    dotted = next((w for w in obj if re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", w)), None)
    if dotted:
        return Action("url", f"Opening {dotted}", {"url": f"https://{dotted}"})
    app = apps.find(phrase)
    if app and not _hit(toks, OPEN) and app[1] < 92:
        app = None  # no "open"/"kholo": only a near-exact app name counts ("right corner" != Hot Corners)
    site = _site([norm_token(w) for w in obj])
    if site and not _hit(toks, OPEN) and site not in [norm_token(w) for w in obj]:
        site = None
    if app and (not site or app[1] >= 90):
        return Action("app", f"Opening {app[0].name}", {"app": app[0]})
    if site:
        return Action("url", f"Opening {site.capitalize()}", {"url": SITES[site]})
    if _hit(toks, OPEN) and len(obj) <= 4:  # not an app or site: maybe something on screen
        return _screen_action(words, toks) or Action("miss", f"Couldn't find {phrase}")
    return None


RULES = (r_shell, r_session, r_view, r_routine, r_timer, r_type, r_read, r_info, r_power, r_volume, r_media,
         r_tile, r_window, r_ask, r_orb, r_browser,
         r_keys, r_undo, r_edit, r_screen, r_focus,
         r_search, r_play, r_close, r_open)


def parse(text: str, apps) -> Action | None:
    text = romanize(text).strip()
    global _raw_words
    pairs = [(w, w.strip(".,!?;:\"'()[]")) for w in text.split()]
    pairs = [(r, w) for r, w in pairs if w]
    _raw_words = [r for r, _ in pairs]
    words = [w for _, w in pairs]
    if not words:
        return None
    toks = [norm_token(w) for w in words]
    low = " ".join(w.lower() for w in words)
    for rule in RULES:
        action = rule(words, toks, low, apps)
        if action:
            return action
    return None
