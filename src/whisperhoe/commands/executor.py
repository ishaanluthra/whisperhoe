"""Runs a parsed Action. Blocking; call from an executor thread."""

import shutil
import subprocess

from . import windows
from .apps import AppIndex
from .parser import Action


def _spawn(*cmd):
    subprocess.Popen(cmd, start_new_session=True, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def _run(*cmd, timeout=5):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)


def run(a: Action) -> str:
    k, args = a.kind, a.args
    if k in ("info", "miss"):
        return a.desc
    if k == "url":
        _spawn("xdg-open", args["url"])
    elif k == "app":
        AppIndex.launch(args["app"])
    elif k == "keys":
        for _ in range(args.get("n", 1)):
            _run("xdotool", "key", "--clearmodifiers", "--delay", "30", *args["keys"])
    elif k == "screen":
        from .. import screen  # loads the OCR engine on first use

        return screen.click_text(args["target"], args["nth"])
    elif k == "type":
        _run("xdotool", "type", "--clearmodifiers", "--delay", "0", "--", args["text"], timeout=15)
    elif k == "volume":
        _run("pactl", *args["args"])
    elif k == "media":
        if shutil.which("playerctl"):
            _run("playerctl", args["cmd"])
        else:
            key = {"next": "XF86AudioNext", "previous": "XF86AudioPrev"}.get(args["cmd"], "XF86AudioPlay")
            _run("xdotool", "key", key)
    elif k == "closewin":
        return a.desc.replace("karun?", "kar di") if windows.close_active() else "Koi window nahi mili"
    elif k == "killapp":
        n = windows.close_matching(args["names"])
        return a.desc.replace("karun?", "kar diya") if n else "Koi window nahi mili"
    elif k == "power":
        _spawn(*args["cmd"])
    elif k == "shell":
        r = _run("bash", "-lc", args["cmd"], timeout=30)
        out = (r.stdout.strip() or r.stderr.strip()).splitlines()
        tail = out[-1][:100] if out else ""
        return f"exit {r.returncode}" + (f": {tail}" if tail else "")
    return a.desc
