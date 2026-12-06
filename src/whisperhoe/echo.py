"""Echo cancellation: hear the user, not the computer.

Loads PipeWire's WebRTC echo canceller in monitor mode (it uses whatever the speakers play as the
reference, so system audio routing is untouched) and exposes a cleaned mic source. The module
lives as long as the pw-cli process we start, so it disappears when whisperhoe exits.
"""

import atexit
import shutil
import subprocess
import time

SOURCE = "whisperhoe_aec"
_ARGS = ("{ library.name = aec/libspa-aec-webrtc monitor.mode = true node.latency = 1024/48000 "
         "capture.props = { node.name = \"whisperhoe_aec_capture\" } "
         f"source.props = {{ node.name = \"{SOURCE}\" node.description = \"whisperhoe mic (echo cancelled)\" }} }}")
_proc: subprocess.Popen | None = None


def _present() -> bool:
    out = subprocess.run(["pactl", "list", "short", "sources"], capture_output=True, text=True,
                         timeout=3).stdout
    return any(line.split("\t")[1:2] == [SOURCE] for line in out.splitlines())


def start() -> str | None:
    """Name of the echo-cancelled source, or None if PipeWire can't provide one."""
    global _proc
    if not shutil.which("pw-cli") or not shutil.which("pactl"):
        return None
    if _present():
        return SOURCE
    _proc = subprocess.Popen(["pw-cli", "-m", "load-module", "libpipewire-module-echo-cancel", _ARGS],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    atexit.register(stop)
    for _ in range(20):
        time.sleep(0.1)
        if _present():
            return SOURCE
    stop()
    return None


def stop():
    global _proc
    if _proc and _proc.poll() is None:
        _proc.terminate()
    _proc = None
