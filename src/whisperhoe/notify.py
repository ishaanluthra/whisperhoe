"""Watch desktop notifications (D-Bus org.freedesktop.Notifications.Notify) so they can be spoken.

Runs `dbus-monitor` on the session bus and parses each Notify call's first strings:
app name, icon, summary, body. Nothing is stored.
"""

import shutil
import subprocess
import threading

_RULE = "type='method_call',interface='org.freedesktop.Notifications',member='Notify'"


class NotificationWatcher(threading.Thread):
    def __init__(self, on_notification):
        super().__init__(daemon=True, name="notify")
        self.on_notification = on_notification  # on_notification(app, summary, body)

    def run(self):
        if not shutil.which("dbus-monitor"):
            return
        proc = subprocess.Popen(["dbus-monitor", "--session", _RULE], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, bufsize=1)
        strings: list[str] | None = None
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("method call") and "member=Notify" in line:
                strings = []
            elif strings is not None and line.startswith("string "):
                strings.append(line[len("string "):].strip().strip('"'))
                if len(strings) == 4:  # app_name, app_icon, summary, body
                    app, _icon, summary, body = strings
                    strings = None
                    try:
                        self.on_notification(app, summary, body)
                    except Exception as exc:  # noqa: BLE001 - never kill the watcher
                        print(f"[notify] {exc!r}")
