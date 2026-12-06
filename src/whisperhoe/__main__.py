import argparse
import asyncio
import fcntl
import os
import signal
import sys
import threading
import wave

import numpy as np

# CTranslate2's CPU threads busy-wait between jobs by default; let them sleep instead
os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")

from . import config  # noqa: E402
from .app import App  # noqa: E402

# per-user private dir only (never shared /tmp): XDG_RUNTIME_DIR or ~/.local/state
STATE_DIR = os.environ.get("XDG_RUNTIME_DIR") or os.path.expanduser("~/.local/state/whisperhoe")
PIDFILE = os.path.join(STATE_DIR, "whisperhoe.pid")
_lock_fd: int | None = None  # held for the life of the process; the kernel drops it on exit


def _open_pidfile() -> int:
    os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
    return os.open(PIDFILE, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)


def _acquire_lock() -> bool:
    """Single-instance lock (flock). False if another instance holds it."""
    global _lock_fd
    fd = _open_pidfile()
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return False
    os.fchmod(fd, 0o600)  # also fixes a file left by an older version
    os.ftruncate(fd, 0)
    os.write(fd, str(os.getpid()).encode())
    _lock_fd = fd
    return True


def _running_pid() -> int | None:
    """PID of the live instance, verified: lock held, our uid, and really whisperhoe."""
    try:
        fd = _open_pidfile()
    except OSError:
        return None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return None  # nobody holds the lock: not running
        except BlockingIOError:
            pass
        pid = int(os.read(fd, 32) or b"0")
    except ValueError:
        return None
    finally:
        os.close(fd)
    try:
        if os.stat(f"/proc/{pid}").st_uid != os.getuid():
            return None
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return pid if b"whisperhoe" in f.read() else None
    except OSError:
        return None


def _transcribe_file(cfg, path: str):
    from .stt import Transcriber

    with wave.open(path, "rb") as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1, "need 16 kHz mono wav"
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype="int16").astype("float32") / 32768
    stt = Transcriber(cfg)
    print(f"[stt] {cfg.model} on {stt.device}")
    print(stt.transcribe(audio))


def _run_headless(cfg):
    try:
        asyncio.run(App(cfg).run())
    except KeyboardInterrupt:
        pass


def _run_overlay(cfg):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from .hints import HintLayer
    from .overlay import Bridge, Overlay

    qapp = QApplication(sys.argv)
    qapp.setQuitOnLastWindowClosed(False)
    bridge = Bridge()
    overlay = Overlay(bridge)  # noqa: F841 - keep a reference
    hints = HintLayer(bridge)  # noqa: F841
    from .panel import ActivityPanel

    panel = ActivityPanel(bridge, cfg.activity_panel)  # noqa: F841
    app = App(cfg, bridge)

    def backend():
        try:
            asyncio.run(app.run())
        except SystemExit as exc:
            print(exc)
        except Exception as exc:  # noqa: BLE001
            print(f"[fatal] {exc!r}")
        finally:
            bridge.quit_requested.emit()

    thread = threading.Thread(target=backend, daemon=True, name="backend")
    thread.start()

    def quit_all():
        if hasattr(app, "loop"):
            app.stop()
        thread.join(2)
        qapp.quit()  # always reached, even if the backend already died

    bridge.quit_requested.connect(quit_all)
    signal.signal(signal.SIGINT, lambda *_: bridge.quit_requested.emit())
    signal.signal(signal.SIGTERM, lambda *_: bridge.quit_requested.emit())
    tick = QTimer()  # lets Python deliver signals while Qt runs
    tick.start(250)
    tick.timeout.connect(lambda: None)
    qapp.exec()


def main():
    p = argparse.ArgumentParser(prog="whisperhoe", description="voice dictation + commands")
    p.add_argument("cmd", nargs="?", choices=["run", "stop", "learned", "forget"], default="run")
    p.add_argument("what", nargs="?", help="for forget: a phrase or word, or 'all'")
    p.add_argument("--no-ui", action="store_true", help="no overlay (headless)")
    p.add_argument("--model", help="override whisper model")
    p.add_argument("--file", help="transcribe a 16 kHz mono wav and exit")
    args = p.parse_args()
    sys.stdout.reconfigure(line_buffering=True)

    if args.cmd == "stop":
        pid = _running_pid()
        if pid:
            os.kill(pid, signal.SIGTERM)
            print(f"stopped {pid}")
        else:
            print("not running")
        return

    if args.cmd in ("learned", "forget"):
        from .learn import Learner

        learner = Learner()
        if args.cmd == "forget":
            print(f"forgot {learner.forget(args.what or '')} entries" if args.what
                  else "usage: whisperhoe forget <phrase|word|all>")
            return
        print("aliases (failed phrase -> what it now means):")
        for k, v in sorted(learner.aliases.items()):
            print(f"  {k!r} -> {v['to']!r}  (x{v['n']})")
        print("vocabulary:", ", ".join(f"{w} x{c}" for w, c in sorted(learner.vocab.items(),
                                                                       key=lambda kv: -kv[1])))
        return

    cfg = config.load()
    if args.model:
        cfg.model = args.model
    if args.file:
        return _transcribe_file(cfg, args.file)

    if not _acquire_lock():
        sys.exit("already running (whisperhoe stop to quit it)")

    (_run_headless if args.no_ui else _run_overlay)(cfg)


if __name__ == "__main__":
    main()
