"""Global hotkeys via XGrabKey (X11). A grab swallows the key so apps never see it."""

import collections
import select
import threading

from Xlib import X, XK, display, error

_MODS = {"ctrl": X.ControlMask, "alt": X.Mod1Mask, "shift": X.ShiftMask, "super": X.Mod4Mask}
_MASK = X.ControlMask | X.Mod1Mask | X.ShiftMask | X.Mod4Mask
_IGNORED = (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)  # caps lock / num lock


def parse_combo(combo: str) -> tuple[str, int]:
    *mods, key = combo.split("+")  # key keeps its case: X keysyms are case-sensitive ("Caps_Lock")
    mask = 0
    for m in mods:
        mask |= _MODS[m.lower()]
    return key, mask


class HotkeyListener(threading.Thread):
    """bindings: {name: "ctrl+space"}. Calls on_press(name) / on_release(name)."""

    def __init__(self, bindings: dict[str, str], on_press, on_release):
        super().__init__(daemon=True, name="hotkey")
        self.bindings = {n: parse_combo(c) for n, c in bindings.items()}
        self.on_press = on_press
        self.on_release = on_release
        self.ready = threading.Event()
        self.error: str | None = None

    def run(self):
        d = display.Display()
        root = d.screen().root
        by_mask: dict[tuple[int, int], str] = {}
        catcher = error.CatchError(error.BadAccess)
        for name, (key, mask) in self.bindings.items():
            keycode = d.keysym_to_keycode(XK.string_to_keysym(key))
            by_mask[(keycode, mask)] = name
            for extra in _IGNORED:
                root.grab_key(keycode, mask | extra, True, X.GrabModeAsync, X.GrabModeAsync,
                              onerror=catcher)
        d.sync()
        if catcher.get_error():
            self.error = "hotkey already taken by another app"
        self.ready.set()
        if self.error:
            return

        held: dict[int, str] = {}  # keycode -> binding name
        deferred: collections.deque = collections.deque()
        while True:
            ev = deferred.popleft() if deferred else d.next_event()
            if ev.type == X.KeyPress:
                name = by_mask.get((ev.detail, ev.state & _MASK))
                if name and ev.detail not in held:
                    held[ev.detail] = name
                    self.on_press(name)
            elif ev.type == X.KeyRelease and ev.detail in held:
                # X autorepeat = release immediately followed by press with same timestamp
                select.select([d.fileno()], [], [], 0.004)  # let a repeat's press arrive
                if d.pending_events():
                    nxt = d.next_event()
                    if nxt.type == X.KeyPress and nxt.detail == ev.detail and nxt.time == ev.time:
                        continue
                    deferred.append(nxt)
                self.on_release(held.pop(ev.detail))
