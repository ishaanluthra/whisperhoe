"""Installed desktop apps: scan .desktop files, fuzzy-find by spoken name, launch."""

import configparser
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .text import norm_phrase, similarity

_DIRS = (
    Path("/usr/share/applications"),
    Path("/usr/local/share/applications"),
    Path.home() / ".local/share/applications",
    Path("/var/lib/flatpak/exports/share/applications"),
    Path.home() / ".local/share/flatpak/exports/share/applications",
)
_FIELD_CODES = re.compile(r"%[a-zA-Z]")


@dataclass
class App:
    name: str
    exec: list[str]
    names: list[str] = field(default_factory=list)  # every spoken form we match against


def scan() -> list[App]:
    found: dict[str, App] = {}
    for d in _DIRS:
        for path in sorted(d.glob("*.desktop")) if d.is_dir() else []:
            cp = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                cp.read(path, encoding="utf-8")
                e = cp["Desktop Entry"]
            except (configparser.Error, KeyError, UnicodeDecodeError):
                continue
            if e.get("Type") != "Application" or e.get("NoDisplay", "").lower() == "true":
                continue
            if e.get("Hidden", "").lower() == "true" or not e.get("Exec") or not e.get("Name"):
                continue
            try:
                argv = shlex.split(_FIELD_CODES.sub("", e["Exec"]))
            except ValueError:
                continue
            names = [e["Name"], path.stem]
            if e.get("GenericName"):
                names.append(e["GenericName"])
            found[path.stem] = App(e["Name"], argv, names)
    return list(found.values())


class AppIndex:
    CUTOFF = 78

    def __init__(self, apps: list[App] | None = None):
        self.apps = scan() if apps is None else apps

    def find(self, query: str) -> tuple[App, float] | None:
        q = norm_phrase(re.sub(r"\bvs\b", "visual studio", query.lower()))
        if not q:
            return None
        qset = set(q.split())
        best: tuple[App, float] | None = None
        for app in self.apps:
            for i, name in enumerate(app.names):
                n = norm_phrase(name)
                score = similarity(q, n)
                if len(qset) == 1:  # 'krom' vs 'google chrome': match any single word
                    score = max(score, *(similarity(q, w) * 0.97 for w in n.split()))
                if qset <= set(n.split()):
                    score = max(score, 95)  # 'code' -> 'visual studio code'
                elif n.startswith(q):
                    score = max(score, 92)
                if i == 2:  # generic names ('web browser') are weaker evidence
                    score -= 5
                if best is None or score > best[1]:
                    best = (app, score)
        return best if best and best[1] >= self.CUTOFF else None

    @staticmethod
    def launch(app: App):
        subprocess.Popen(app.exec, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
