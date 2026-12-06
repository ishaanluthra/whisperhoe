"""Learns from use, locally and visibly (plain JSON files you can read and edit).

- aliases.json: a phrase that failed, followed within WINDOW_S by a rephrase that worked, is
  remembered ("krom kholo" -> "chrome kholo"). Only used when the parser cannot handle the phrase.
- vocab.json: names you use (apps and screen targets that worked, capitalised words you dictate),
  fed to whisper as hotwords.
- history.jsonl: commands only (never dictated text): what was heard, what ran, did it work.
Risky actions (anything needing confirmation) are never learned.
"""

import json
import os
import re
import time
from pathlib import Path

from rapidfuzz import fuzz, process

from .commands.text import norm_phrase

DIR = Path.home() / ".local" / "share" / "whisperhoe"
WINDOW_S = 20
HISTORY_KEEP = 1000
VOCAB_MIN = 2  # a word must be seen this often to become a hotword
HOTWORDS_MAX = 20
FAILED = ("couldn't find",)


_NOISE = {"yo", "yoyo", "hey", "hm", "hmm", "ok", "okay", "haan", "ha", "nahi", "the", "a", "and", "um",
          "uh", "bye", "jarvis", "please", "karo", "kar", "do", "yes", "no"}


_VERBS = {norm_phrase(w) for w in ("click", "press", "open", "kholo", "khol", "key", "on", "to", "pe",
                                   "par", "dabao", "chalao", "lagao", "the", "ki", "hai")}


def is_rephrase(failed_key: str, worked: str) -> bool:
    """Only learn when the second attempt is clearly the same request said better: the failed phrase
    has real words (not just the wake name or filler) and shares sound/words with the one that worked.
    ("open filevox" -> "open firefox" yes; "yo yo" -> "right corner" no.)"""
    words = [w for w in failed_key.split() if w not in _NOISE]
    if len(words) < 2 and not (len(words) == 1 and len(words[0]) >= 6):
        return False
    content = lambda ws: [w for w in ws if w not in _VERBS]  # noqa: E731 - compare what, not how
    a_words, b_words = content(words), content([w for w in norm_phrase(worked).split() if w not in _NOISE])
    a, b = " ".join(a_words or words), " ".join(b_words or norm_phrase(worked).split())
    return max(fuzz.token_set_ratio(a, b), fuzz.ratio(a, b)) >= 60


def failed(message: str) -> bool:
    low = message.lower()
    return any(f in low for f in FAILED)


class Learner:
    def __init__(self, directory: Path = DIR):
        self.dir = directory
        self.dir.mkdir(parents=True, exist_ok=True)
        self.aliases: dict = self._load("aliases.json")  # normalised failed phrase -> {to, n}
        self.vocab: dict = self._load("vocab.json")  # word -> count
        self._miss: tuple[str, float] | None = None
        self._trim_history()

    # ---- storage -------------------------------------------------------------------------
    def _load(self, name: str) -> dict:
        try:
            return json.loads((self.dir / name).read_text())
        except (OSError, ValueError):
            return {}

    def _save(self, name: str, data: dict):
        tmp = self.dir / (name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True))
        os.chmod(tmp, 0o600)
        tmp.replace(self.dir / name)

    def _trim_history(self):
        path = self.dir / "history.jsonl"
        try:
            lines = path.read_text().splitlines()
        except OSError:
            return
        if len(lines) > HISTORY_KEEP * 2:
            path.write_text("\n".join(lines[-HISTORY_KEEP:]) + "\n")

    def log(self, heard: str, desc: str, ok: bool):
        entry = {"t": int(time.time()), "heard": heard, "did": desc, "ok": ok}
        path = self.dir / "history.jsonl"
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        os.chmod(path, 0o600)

    # ---- aliases -------------------------------------------------------------------------
    def rewrite(self, text: str) -> str:
        """The phrase that worked last time for this (or a near-identical) failed phrase."""
        key = norm_phrase(text)
        if not key or not self.aliases:
            return text
        if key not in self.aliases:
            near = process.extractOne(key, self.aliases.keys(), scorer=fuzz.ratio, score_cutoff=90)
            if not near:
                return text
            key = near[0]
        return self.aliases[key]["to"]

    def result(self, heard: str, action, ok: bool, learn: bool = True):
        """Record one command attempt. `action` is None when nothing was understood."""
        self.log(heard, action.desc if action else "", ok)
        now = time.monotonic()
        if not ok:
            self._miss = (heard, now)
            return
        if action is not None:
            self._note_vocab(action)
        if (learn and self._miss and now - self._miss[1] <= WINDOW_S and action is not None
                and not action.confirm and action.kind not in ("info", "miss")):
            old, self._miss = self._miss[0], None
            key = norm_phrase(old)
            if key and key != norm_phrase(heard) and len(key.split()) <= 8 and is_rephrase(key, heard):
                n = self.aliases.get(key, {}).get("n", 0) + 1
                self.aliases[key] = {"to": heard, "n": n}
                self._save("aliases.json", self.aliases)

    # ---- vocabulary ----------------------------------------------------------------------
    def _bump(self, word: str):
        self.vocab[word] = self.vocab.get(word, 0) + 1
        if len(self.vocab) > 400:  # keep the most used
            keep = sorted(self.vocab.items(), key=lambda kv: -kv[1])[:300]
            self.vocab = dict(keep)

    def _note_vocab(self, action):
        app = action.args.get("app")
        name = (app.name if app else None) if action.kind == "app" else action.args.get("target")
        if name:
            self._bump(name)
            self._save("vocab.json", self.vocab)

    def note_dictation(self, text: str):
        """Count capitalised words that are not sentence starts: probably names."""
        words = text.split()
        found = False
        for prev, w in zip(words, words[1:]):
            clean = w.strip(".,!?;:\"'()")
            if (len(clean) >= 3 and clean[0].isupper() and clean[1:].islower()
                    and not prev.endswith((".", "!", "?"))):
                self._bump(clean)
                found = True
        if found:
            self._save("vocab.json", self.vocab)

    def hotwords(self) -> str:
        top = sorted(((c, w) for w, c in self.vocab.items() if c >= VOCAB_MIN), reverse=True)
        return ", ".join(re.sub(r"[^\w\s'-]", "", w) for _, w in top[:HOTWORDS_MAX])

    # ---- housekeeping (CLI) --------------------------------------------------------------
    def forget(self, what: str) -> int:
        """'all' wipes everything learned; otherwise removes aliases/vocab containing `what`."""
        before = len(self.aliases) + len(self.vocab)
        if what == "all":
            self.aliases, self.vocab = {}, {}
            (self.dir / "history.jsonl").unlink(missing_ok=True)
        else:
            w = norm_phrase(what)
            self.aliases = {k: v for k, v in self.aliases.items()
                            if w not in k and w not in norm_phrase(v["to"])}
            self.vocab = {k: v for k, v in self.vocab.items() if w not in norm_phrase(k)}
        self._save("aliases.json", self.aliases)
        self._save("vocab.json", self.vocab)
        return before - len(self.aliases) - len(self.vocab)
