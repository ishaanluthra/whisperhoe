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
        repeat = ["--repeat", str(args["repeat"]), "--delay", "4"] if args.get("repeat") else []
        for _ in range(args.get("n", 1)):
            _run("xdotool", "key", "--clearmodifiers", *repeat, *args["keys"], timeout=30)
    elif k == "screen":
        from .. import screen  # loads the OCR engine on first use

        return screen.click_text(args["target"], args["nth"], args.get("button", 1),
                                 args.get("count", 1), args.get("fallback_url"))
    elif k == "tile":
        from .. import screen

        return screen.click_tile(args["nth"])
    elif k == "focus":
        title = windows.focus_matching(args["names"])
        return f"Switched to {title or args['names'][0]}" if title is not None else "Couldn't find that window"
    elif k == "type":
        from ..inject import type_text

        type_text(args["text"])
    elif k == "volume":
        _run("pactl", *args["args"])
    elif k == "media":
        if shutil.which("playerctl"):
            _run("playerctl", args["cmd"])
        else:
            key = {"next": "XF86AudioNext", "previous": "XF86AudioPrev"}.get(args["cmd"], "XF86AudioPlay")
            _run("xdotool", "key", key)
    elif k == "closewin":
        return "Closed the window" if windows.close_active() else "Couldn't find a window"
    elif k == "killapp":
        n = windows.close_matching(args["names"])
        return a.desc.replace("Close ", "Closed ").rstrip("?") if n else "Couldn't find that window"
    elif k == "power":
        _spawn(*args["cmd"])
    elif k == "shell":
        r = _run("bash", "-lc", args["cmd"], timeout=30)
        out = (r.stdout.strip() or r.stderr.strip()).splitlines()
        tail = out[-1][:100] if out else ""
        return f"exit {r.returncode}" + (f": {tail}" if tail else "")
    return a.desc
