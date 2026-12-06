"""Click things by name through the accessibility tree (AT-SPI), the way screen readers see apps.

Instant (no screenshot, no OCR) and exact: buttons, links, tabs and icon buttons come with their
names ("Like", "Search", "Notifications"), so they can be pressed directly. Apps only publish
the tree while the session says a screen reader is active, so `enable()` sets that flag; apps
started before it need a restart. Falls back to nothing (the caller uses OCR) when an app has
no tree.
"""

import subprocess
import time
from dataclasses import dataclass

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, Gio, GLib  # noqa: E402

CLICKABLE = {
    "push button", "toggle button", "link", "menu item", "check menu item", "radio menu item",
    "page tab", "list item", "check box", "radio button", "combo box", "tree item", "menu",
    "button", "icon", "image", "heading", "table cell", "entry", "text", "section",
}
NODE_LIMIT = 4000
TIME_BUDGET_S = 0.8
_PRESS = ("click", "press", "jump", "activate", "toggle", "open", "invoke")


@dataclass
class Element:
    name: str
    role: str
    x: int
    y: int
    w: int
    h: int
    acc: object  # Atspi.Accessible

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2


def enable():
    """Tell apps a screen reader is present so they publish their accessibility trees."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "Set",
                      GLib.Variant("(ssv)", ("org.a11y.Status", "IsEnabled", GLib.Variant("b", True))),
                      None, Gio.DBusCallFlags.NONE, 2000, None)
    except GLib.Error as exc:
        print(f"[a11y] could not enable: {exc.message}")


def _active_pid() -> int | None:
    out = subprocess.run(["xdotool", "getactivewindow", "getwindowpid"], capture_output=True,
                         text=True, timeout=2).stdout.strip()
    return int(out) if out.isdigit() else None


def _app_for(pid: int):
    desktop = Atspi.get_desktop(0)
    for i in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(i)
        try:
            if app is not None and app.get_process_id() == pid:
                return app
        except GLib.Error:
            continue
    return None


def _active_frame(app):
    frames = [app.get_child_at_index(i) for i in range(app.get_child_count())]
    frames = [f for f in frames if f is not None]
    for f in frames:
        try:
            if f.get_state_set().contains(Atspi.StateType.ACTIVE):
                return f
        except GLib.Error:
            continue
    return frames[0] if frames else None


def elements() -> list[Element]:
    """Named, visible, clickable things in the focused window. Empty if the app has no tree."""
    pid = _active_pid()
    app = _app_for(pid) if pid else None
    root = _active_frame(app) if app else None
    if root is None:
        return []
    found, queue, seen, t0 = [], [root], 0, time.monotonic()
    while queue and seen < NODE_LIMIT and time.monotonic() - t0 < TIME_BUDGET_S:
        node = queue.pop(0)
        seen += 1
        try:
            states = node.get_state_set()
            if not states.contains(Atspi.StateType.SHOWING):
                continue
            role = node.get_role_name()
            name = (node.get_name() or "").strip()
            if name and role in CLICKABLE:
                r = node.get_extents(Atspi.CoordType.SCREEN)
                if r.width > 2 and r.height > 2:
                    found.append(Element(name, role, r.x, r.y, r.width, r.height, node))
            queue.extend(c for c in (node.get_child_at_index(i) for i in range(node.get_child_count()))
                         if c is not None)
        except GLib.Error:
            continue
    return found


def window_text(max_chars: int = 4000) -> str:
    """Readable text of the focused window (headings, paragraphs, labels), for the brain."""
    pid = _active_pid()
    app = _app_for(pid) if pid else None
    root = _active_frame(app) if app else None
    if root is None:
        return ""
    out, queue, seen, total, t0 = [], [root], set(), 0, time.monotonic()
    while queue and total < max_chars and len(seen) < NODE_LIMIT and time.monotonic() - t0 < TIME_BUDGET_S:
        node = queue.pop(0)
        try:
            if not node.get_state_set().contains(Atspi.StateType.SHOWING):
                continue
            name = " ".join((node.get_name() or "").split())
            if name and name not in seen:
                seen.add(name)
                out.append(name)
                total += len(name) + 1
            queue.extend(c for c in (node.get_child_at_index(i) for i in range(node.get_child_count()))
                         if c is not None)
        except GLib.Error:
            continue
    return "\n".join(out)[:max_chars]


def press(el: Element) -> bool:
    """Activate through the app's own action (no mouse). False if it has none."""
    try:
        action = el.acc.get_action_iface()
        if action is None:
            return False
        names = [(action.get_action_name(i) or "").lower() for i in range(action.get_n_actions())]
        for i, name in enumerate(names):
            if any(p in name for p in _PRESS):
                return bool(action.do_action(i))
        return bool(names) and bool(action.do_action(0))
    except GLib.Error:
        return False
