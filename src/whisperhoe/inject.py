"""Put text into the focused window (X11): clipboard paste, then restore the clipboard."""

import subprocess

from .commands.text import plain
import time

_TERMINALS = {"kitty", "alacritty", "konsole", "xterm", "urxvt", "foot", "wezterm",
              "gnome-terminal", "xfce4-terminal", "terminator", "tilix", "st", "ghostty"}
_TERMINAL_HINTS = ("term", "kitty", "alacritty", "konsole", "foot", "tilix", "ghostty", "st-256color",
                   "tmux", "wezterm", "console")
EXTRA_TERMINALS: set[str] = set()  # user additions from config


def _run(*cmd, data: bytes | None = None, capture=False):
    return subprocess.run(cmd, input=data, capture_output=capture, check=False, timeout=3)


def is_terminal() -> bool:
    """Is the focused window a terminal? Fails closed: unknown counts as a terminal."""
    cls = _focused_class()
    if not cls:
        return True
    return (cls in _TERMINALS or cls in EXTRA_TERMINALS
            or any(h in cls for h in _TERMINAL_HINTS))


def _focused_class() -> str:
    try:
        out = _run("xdotool", "getactivewindow", "getwindowclassname", capture=True)
        return out.stdout.decode().strip().lower()
    except Exception:  # noqa: BLE001
        return ""


def _get_clipboard() -> bytes | None:
    try:
        out = _run("xclip", "-selection", "clipboard", "-o", capture=True)
        return out.stdout if out.returncode == 0 else None
    except Exception:  # noqa: BLE001
        return None


def _set_clipboard(data: bytes):
    # xclip stays alive to serve the selection; don't wait on it
    p = subprocess.Popen(["xclip", "-selection", "clipboard"], stdin=subprocess.PIPE,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    p.stdin.write(data)
    p.stdin.close()


PLAIN = True  # lowercase, no punctuation (set from config by the app)


def type_text(text: str, paste: bool = True, raw: bool = False):
    """raw=True types exactly (spoken 'full stop' etc.); otherwise follows PLAIN."""
    if PLAIN and not raw:
        lead = " " if text.startswith(" ") else ""
        text = lead + plain(text)
    if not text.strip():
        return
    if not paste:
        _run("xdotool", "type", "--clearmodifiers", "--delay", "0", "--", text)
        return
    old = _get_clipboard()
    _set_clipboard(text.encode())
    time.sleep(0.03)
    combo = "ctrl+shift+v" if _focused_class() in _TERMINALS else "ctrl+v"
    _run("xdotool", "key", "--clearmodifiers", combo)
    time.sleep(0.15)
    if old is not None:
        _set_clipboard(old)
