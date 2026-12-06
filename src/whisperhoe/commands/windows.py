"""Close windows politely (X11 WM_DELETE_WINDOW), the way the title-bar x does.

xdotool's windowquit needs EWMH support that tiling WMs like dwm lack, so we send the
protocol message ourselves and fall back to SIGTERM for clients that ignore it.
"""

import os
import signal

from Xlib import X, display
from Xlib.protocol import event

from .text import similarity

MATCH = 80


def _windows(d):
    root = d.screen().root
    prop = root.get_full_property(d.intern_atom("_NET_CLIENT_LIST"), X.AnyPropertyType)
    return [d.create_resource_object("window", i) for i in (prop.value if prop else [])]


def _info(d, w) -> tuple[list[str], int | None]:
    """(names to match against: wm class parts + title, pid)."""
    names: list[str] = []
    try:
        names += [c for c in (w.get_wm_class() or ()) if c]
        title = w.get_full_property(d.intern_atom("_NET_WM_NAME"), 0)
        names.append(title.value.decode("utf-8", "replace") if title else (w.get_wm_name() or ""))
        pid = w.get_full_property(d.intern_atom("_NET_WM_PID"), X.AnyPropertyType)
        return names, (int(pid.value[0]) if pid else None)
    except Exception:  # noqa: BLE001 - window vanished mid-query
        return names, None


def _close(d, w, pid: int | None):
    delete = d.intern_atom("WM_DELETE_WINDOW")
    if delete in (w.get_wm_protocols() or []):
        msg = event.ClientMessage(window=w, client_type=d.intern_atom("WM_PROTOCOLS"),
                                  data=(32, [delete, X.CurrentTime, 0, 0, 0]))
        w.send_event(msg, event_mask=X.NoEventMask)
    elif pid:
        os.kill(pid, signal.SIGTERM)


def close_matching(candidates: list[str]) -> int:
    """Close every window whose class or title matches one of the spoken/app names."""
    d = display.Display()
    try:
        closed = 0
        for w in _windows(d):
            names, pid = _info(d, w)
            if any(similarity(c, n) >= MATCH or (len(c) >= 4 and c.lower() in n.lower())
                   for c in candidates if c for n in names if n):
                _close(d, w, pid)
                closed += 1
        d.flush()
        return closed
    finally:
        d.close()


def focus_matching(candidates: list[str]) -> str | None:
    """Raise and focus the first window matching a name. Returns its title, or None."""
    d = display.Display()
    try:
        for w in _windows(d):
            names, _ = _info(d, w)
            if any(similarity(c, n) >= MATCH or (len(c) >= 4 and c.lower() in n.lower())
                   for c in candidates if c for n in names if n):
                root = d.screen().root
                msg = event.ClientMessage(window=w, client_type=d.intern_atom("_NET_ACTIVE_WINDOW"),
                                          data=(32, [2, X.CurrentTime, 0, 0, 0]))
                root.send_event(msg, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
                w.configure(stack_mode=X.Above)
                w.set_input_focus(X.RevertToParent, X.CurrentTime)
                d.flush()
                return names[-1] if names else ""
        return None
    finally:
        d.close()


def close_active() -> bool:
    d = display.Display()
    try:
        prop = d.screen().root.get_full_property(d.intern_atom("_NET_ACTIVE_WINDOW"),
                                                 X.AnyPropertyType)
        if not prop or not prop.value[0]:
            return False
        w = d.create_resource_object("window", int(prop.value[0]))
        _close(d, w, _info(d, w)[1])
        d.flush()
        return True
    finally:
        d.close()
