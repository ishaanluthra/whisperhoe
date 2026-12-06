"""Backend: hotkeys -> mic -> whisper -> (dictate | command), reporting to a UI object.

The UI object needs: state(str), level(float), note(label, text, seconds).
"""

import asyncio
import time

from . import commands
from .audio import SAMPLE_RATE, Recorder
from .commands.text import romanize
from .config import Config
from .hotkey import HotkeyListener
from .inject import type_text
from .learn import Learner, failed
from .persona import Persona, greeting
from .stt import Transcriber


class NullUI:
    def state(self, s): pass
    def level(self, v): pass
    def move(self, fx, fy): pass
    def note(self, label, text, seconds): print(f"[{label}] {text}")


class App:
    def __init__(self, cfg: Config, ui=None):
        self.cfg = cfg
        self.ui = ui or NullUI()
        self.state = "loading"
        self.mode = "dictate"
        self.toggled = False
        self.press_t = 0.0
        self.pending: commands.Action | None = None
        self.pending_deadline = 0.0
        self._last_level_t = 0.0

    def stop(self):
        try:
            self.loop.call_soon_threadsafe(self._stop.set)
        except RuntimeError:  # loop already closed
            pass

    async def run(self):
        self.loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        self._set("loading")
        self.stt = await self.loop.run_in_executor(None, Transcriber, self.cfg)
        self.apps = await self.loop.run_in_executor(None, commands.AppIndex)
        self.learn = Learner()
        self.persona = Persona()
        self.voice = None
        if self.cfg.voice:
            try:
                from .voice import Voice

                self.voice = await self.loop.run_in_executor(
                    None, Voice, self.cfg.voice_name, self.ui.level, self._on_speaking)
            except Exception as exc:  # noqa: BLE001 - voice is optional
                print(f"[voice] off: {exc!r}")
        self.stt.hotwords = self.learn.hotwords()
        print(f"[stt] {self.cfg.model} on {self.stt.device}; {len(self.apps.apps)} apps indexed")

        self.rec = Recorder(self._on_level, self.cfg.input_device, self.cfg.preroll_s)
        self.rec.open()
        hotkeys = HotkeyListener(
            {"dictate": self.cfg.hotkey_dictate, "command": self.cfg.hotkey_command},
            lambda n: asyncio.run_coroutine_threadsafe(self.on_press(n), self.loop),
            lambda n: asyncio.run_coroutine_threadsafe(self.on_release(n), self.loop),
        )
        hotkeys.start()
        hotkeys.ready.wait()
        if hotkeys.error:
            self._set("error")
            self.ui.note("Error", hotkeys.error, 0)
            raise SystemExit(f"[hotkey] {hotkeys.error}")

        self._set("idle")
        hello = greeting()
        self.ui.note("", hello, 4)
        self.say(hello)
        print(f"[ready] {self.cfg.hotkey_dictate}: dictate | {self.cfg.hotkey_command}: command")
        try:
            await self._stop.wait()
        finally:
            self.rec.close()

    def _set(self, state: str):
        self.state = state
        self.ui.state(state)

    def _on_level(self, rms: float):
        now = time.monotonic()
        if now - self._last_level_t >= 0.025:
            self._last_level_t = now
            self.ui.level(min(1.0, rms * 8))

    def say(self, text: str):
        if self.voice:
            self.voice.say(text)

    def _on_speaking(self, speaking: bool):  # called from the voice thread
        def apply():
            if speaking and self.state == "idle":
                self._set("speaking")
            elif not speaking and self.state == "speaking":
                self._set("idle")
        self.loop.call_soon_threadsafe(apply)

    async def on_press(self, name: str):
        if self.voice:
            self.voice.stop()  # barge in: your voice beats mine
        if self.state == "speaking":
            self.state = "idle"
        if self.state == "listening" and self.toggled:
            await self._finish()
            return
        if self.state == "confirming" and name != "command":
            return
        if self.state not in ("idle", "confirming"):
            return
        self.mode, self.toggled, self.press_t = name, False, time.monotonic()
        self.rec.begin()
        self._set("listening")
        self._cap = self.loop.call_later(self.cfg.max_record_s, self._cap_hit)
        if self.pending:
            self.ui.note("Confirm", f"{self.pending.desc}  (haan / nahi)", 0)
        else:
            self.ui.note("Command" if name == "command" else "Dictate", "boliye...", 0)

    async def on_release(self, name: str):
        if self.state != "listening":
            return
        if not self.toggled and (time.monotonic() - self.press_t) * 1000 < self.cfg.tap_ms:
            self.toggled = True  # quick tap: keep listening until next press
            return
        await self._finish()

    def _cap_hit(self):
        if self.state == "listening":  # forgotten toggle: stop and use what we have
            asyncio.ensure_future(self._finish())

    async def _finish(self):
        if self.state != "listening":
            return
        self._cap.cancel()
        audio = self.rec.end()
        self.toggled = False
        self._set("thinking")
        t0 = time.monotonic()
        try:
            # a stuck decode must never leave the app deaf: give up and go back to idle
            budget = 20 + len(audio) / SAMPLE_RATE
            text = await asyncio.wait_for(
                self.loop.run_in_executor(None, self.stt.transcribe, audio), budget)
            ms = int((time.monotonic() - t0) * 1000)
            print(f"[{ms}ms] {self.mode}: {text!r}")
            if not text:
                self.ui.note("", "kuch suna nahi", 2.5)
                self._back()
            elif self.mode == "dictate":
                text = romanize(text)
                self.learn.note_dictation(text)
                self.stt.hotwords = self.learn.hotwords()
                await self.loop.run_in_executor(None, type_text, text, self.cfg.paste)
                self.ui.note("Typed", text, 4)
                self._back()
            else:
                await self._command(text)
        except Exception as exc:  # noqa: BLE001 - keep the daemon alive
            print(f"[error] {exc!r}")
            self.pending = None
            self._set("error")
            self.ui.note("Error", (str(exc) or type(exc).__name__)[:80], 3)
            await asyncio.sleep(2)
            self._set("idle")

    def _back(self):
        self._set("confirming" if self.pending else "idle")

    async def _command(self, text: str):
        if self.pending:
            action, self.pending = self.pending, None
            ans = commands.answer(text)
            if time.monotonic() > self.pending_deadline:
                self.ui.note("", "time out, dobara bolo", 3)
            elif ans == "yes":
                msg = await self.loop.run_in_executor(None, commands.run, action)
                self.learn.log(action.desc, action.desc, not failed(msg))  # risky: logged, not learned
                label, caption, spoken = self.persona.ran(action, msg)
                self.ui.note(label, caption, 4)
                self.say(spoken)
            else:
                self.ui.note("Cancel", "Okay, cancelled.", 2.5)
                self.say("Okay, cancelled.")
            self._set("idle")
            return
        action, via_alias = self.persona.resolve(text) or commands.parse(text, self.apps), False
        if action is None or action.kind == "miss":  # learned aliases only fill gaps
            alt = self.learn.rewrite(text)
            retry = commands.parse(alt, self.apps) if alt != text else None
            if retry and retry.kind != "miss":
                action, via_alias = retry, True
        if action is None or action.kind == "miss":
            self.learn.result(text, None, False)
            huh = self.persona.huh()
            self.ui.note(action.desc if action else huh, text, 4)
            self.say(huh if action is None else "I couldn't find that.")
            self._set("idle")
        elif action.confirm:
            self.pending = action
            self.pending_deadline = time.monotonic() + self.cfg.confirm_timeout_s
            self._set("confirming")
            self.ui.note("Confirm?  haan / nahi", action.desc, 0)
            self.say(self.persona.confirm_line(action))
            self.loop.call_later(self.cfg.confirm_timeout_s, self._expire, action)
        else:
            msg = await self._execute(action)
            self.learn.result(text, action, not failed(msg), learn=not via_alias)
            self.stt.hotwords = self.learn.hotwords()
            label, caption, spoken = self.persona.ran(action, msg)
            self.ui.note(label, caption, 4)
            self._set("idle")
            self.say(spoken)

    async def _execute(self, action) -> str:
        if action.kind == "orb":  # the orb lives in the UI, not in the executor
            self.ui.move(*action.args["pos"])
            return action.desc
        return await self.loop.run_in_executor(None, commands.run, action)

    def _expire(self, action):
        if self.pending is action and self.state == "confirming":
            self.pending = None
            self.ui.note("", "confirm time out", 2.5)
            self._set("idle")
