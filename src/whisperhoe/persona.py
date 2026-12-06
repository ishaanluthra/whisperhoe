"""Personality without AI: short spoken replies, a greeting, and short-term context.

You talk to it in Hinglish; it answers in brief English lines (they suit the TTS voice).
Context lets follow-ups work: "phir se" repeats the last command, "isko band karo" closes the
app opened last.
"""

import random
import re
from datetime import datetime

from .commands.parser import Action, _hit, _n
from .commands.text import norm_token, romanize

REPEAT = _n("phir", "fir", "dobara", "again", "repeat", "wapas")
SE = _n("se", "baar", "karo", "kar", "do")
PRONOUN = _n("isko", "usko", "ise", "use", "it", "that", "wo", "woh", "ye", "yeh", "isse", "usse")
CLOSE = _n("close", "band", "bandh", "exit", "quit", "kill", "hatao")

_REPLIES = {
    "app": ["Opening {name}.", "Here's {name}.", "{name}, coming up."],
    "url": ["Done.", "Here you go.", "Opened it."],
    "keys": ["Done.", "Got it."],
    "volume": ["{msg}."],
    "media": ["{msg}."],
    "screen": ["{msg}."],
    "type": ["Typed it."],
    "orb": ["Moving.", "How's this?", "Right here."],
    "killapp": ["Closed.", "Done, it's closed."],
    "closewin": ["Closed.", "Done."],
    "done": ["Done.", "All set.", "Got it."],
}
_HUH = ["Sorry, I didn't catch that.", "Say that again?", "Hmm, I'm not sure what you mean."]
_LABELS = {"app": "Opening", "url": "Browser", "keys": "Done", "volume": "Volume", "media": "Music",
           "screen": "Click", "type": "Typed", "orb": "Moving", "info": "", "done": "Done",
           "killapp": "Closed", "closewin": "Closed"}
_CONFIRM = {"killapp": "Close {name}?", "closewin": "Close this window?",
            "shell": "Run that command?", "power": "Are you sure?"}


def greeting() -> str:
    h = datetime.now().hour
    part = "Good morning" if 5 <= h < 12 else "Good afternoon" if h < 17 else "Good evening"
    return random.choice([f"{part}. I'm ready.", f"{part}. What can I do?", f"{part}."])


class Persona:
    def __init__(self):
        self.last: Action | None = None  # last command that ran
        self.last_app: Action | None = None
        self._said = ""

    def _pick(self, options: list[str], **fmt) -> str:
        choice = random.choice([o for o in options if o != self._said] or options)
        self._said = choice
        try:
            return choice.format(**fmt)
        except (KeyError, IndexError):
            return fmt.get("msg", choice)

    def resolve(self, text: str) -> Action | None:
        """Follow-ups that need memory of what just happened."""
        toks = [norm_token(w) for w in romanize(text).split()]
        if not toks:
            return None
        if _hit(toks, REPEAT) and set(toks) <= REPEAT | SE and self.last and not self.last.confirm:
            return self.last
        if _hit(toks, CLOSE) and _hit(toks, PRONOUN) and self.last_app:
            app = self.last_app.args["app"]
            return Action("killapp", f"{app.name} band karun?",
                          {"names": [app.name, app.exec[0].rsplit("/", 1)[-1]]}, confirm=True)
        return None

    def ran(self, action: Action, msg: str) -> tuple[str, str, str]:
        """Remember the action; return (label, caption, spoken line)."""
        self.last = action
        if action.kind == "app":
            self.last_app = action
        label = _LABELS.get(action.kind, "Done")
        if "nahi" in msg:  # parser/executor failure messages are Hinglish
            return label, msg, "I couldn't find that."
        if action.kind == "info":
            spoken = msg.replace("Abhi ", "It's ").replace("Aaj ", "Today is ")
            return label, msg, spoken
        kind = action.kind if action.kind in _REPLIES else "done"
        name = action.args["app"].name if action.kind == "app" else ""
        reply = self._pick(_REPLIES[kind], name=name, msg=msg.rstrip("."))
        return label, reply, reply

    def confirm_line(self, action: Action) -> str:
        name = re.sub(r"\s*band karun\?$", "", action.desc)
        return _CONFIRM.get(action.kind, "Are you sure?").format(name=name)

    def huh(self) -> str:
        return self._pick(_HUH)
