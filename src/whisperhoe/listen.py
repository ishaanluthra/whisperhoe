"""Hands-free listening on the always-open mic: a wake word, then capture until you stop talking.

The audio callback only enqueues blocks; all work happens on this thread. Modes:
  wake    - run the wake-word model (~2% of one core), call on_wake() when it fires
  capture - collect one utterance with an energy end-pointer, call on_utterance(audio)
  hold    - ignore audio (while we speak, transcribe, or a hotkey owns the mic)
"""

import queue
import re
import threading
import time

import numpy as np

from .audio import SAMPLE_RATE

FRAME = 1280  # 80 ms, openWakeWord's native frame


class Endpointer:
    """Energy VAD with an adaptive noise floor. Collects one utterance with a short pre-roll."""

    PREROLL_S = 0.3
    ONSET_BLOCKS = 3  # ~96 ms of consecutive loud blocks before we call it speech (ignores clicks)

    def __init__(self):
        self.floor = 0.004
        self.arm(None)

    def arm(self, start_timeout_s: float | None, silence_s: float = 0.8, max_s: float = 20.0,
            skip_s: float = 0.0):
        self.start_timeout, self.silence_s, self.max_s, self.skip = (start_timeout_s, silence_s,
                                                                    max_s, skip_s)
        self.chunks: list[np.ndarray] = []
        self.speaking = False
        self.loud_run = 0
        self.quiet = self.waited = self.length = 0.0

    def feed(self, block: np.ndarray) -> str | None:
        """None while collecting; 'done' when the utterance ended; 'timeout' if nobody spoke."""
        dt = len(block) / SAMPLE_RATE
        if self.skip > 0:  # e.g. our own wake chime
            self.skip -= dt
            return None
        rms = float(np.sqrt(np.mean(block * block)))
        loud = rms > max(0.012, self.floor * 3)
        if not self.speaking:
            self.loud_run = self.loud_run + 1 if loud else 0
            if not loud:
                self.floor = 0.97 * self.floor + 0.03 * rms
            self.chunks.append(block)
            keep = int(self.PREROLL_S * SAMPLE_RATE / len(block)) + self.ONSET_BLOCKS
            del self.chunks[:-keep]
            if self.loud_run >= self.ONSET_BLOCKS:
                self.speaking = True
                self.length = len(self.chunks) * dt
                return None
            self.waited += dt
            if self.start_timeout is not None and self.waited >= self.start_timeout:
                return "timeout"
            return None
        self.chunks.append(block)
        self.length += dt
        self.quiet = 0.0 if loud else self.quiet + dt
        if self.quiet >= self.silence_s or self.length >= self.max_s:
            return "done"
        return None

    def audio(self) -> np.ndarray:
        return np.concatenate(self.chunks) if self.chunks else np.zeros(0, np.float32)


def starts_with_name(text: str, name: str) -> int | None:
    """Words left after `name` if the text starts with it ('yoyo', 'yo-yo', 'yo yo', 'hey yoyo'),
    else None."""
    from rapidfuzz import fuzz

    words = [re.sub(r"[^a-z0-9]", "", w.lower()) for w in text.split()]
    words = [w for w in words if w]
    if words[:2] == ["wake", "up"]:  # "wake up yoyo"
        words = words[2:]
    for i in range(min(2, len(words))):
        for span in (1, 2):
            cand = "".join(words[i:i + span])
            if len(words) >= i + span and fuzz.ratio(cand, name.lower()) >= 85:
                return len(words) - i - span
    return None


class Spotter(threading.Thread):
    """Spots a spoken name ("yoyo") at the start of short utterances with Whisper tiny on CPU.

    Catches the bare word the wake-word model misses. Only utterances that end in a pause and
    are short are checked, so continuous video audio costs almost nothing.
    """

    MAX_S = 6.0
    HEAD_S = 2.5  # only the first seconds matter

    def __init__(self, word: str, on_hit):
        super().__init__(daemon=True, name="spotter")
        from faster_whisper import WhisperModel

        self.word = word.lower()
        # an example sentence teaches tiny the made-up word ("Young you" without it)
        self.prompt = f"{word.capitalize()}, open YouTube."
        self.on_hit = on_hit  # on_hit(audio)
        try:  # GPU: ~40 ms per check and no CPU load; CPU only as a fallback
            self.model = WhisperModel("tiny.en", device="cuda", compute_type="int8_float16")
        except Exception:  # noqa: BLE001
            self.model = WhisperModel("tiny.en", device="cpu", compute_type="int8", cpu_threads=2)
        list(self.model.transcribe(np.zeros(SAMPLE_RATE, np.float32), language="en")[0])  # warm up
        self.q: queue.Queue[np.ndarray] = queue.Queue(maxsize=4)

    def submit(self, audio: np.ndarray):
        if len(audio) <= self.MAX_S * SAMPLE_RATE:
            try:
                self.q.put_nowait(audio)
            except queue.Full:
                pass

    def heard(self, text: str) -> int | None:
        return starts_with_name(text, self.word)

    def run(self):
        while True:
            audio = self.q.get()
            head = audio[: int(self.HEAD_S * SAMPLE_RATE)]
            segs, _ = self.model.transcribe(head, language="en", beam_size=1, temperature=0.0,
                                            vad_filter=False, without_timestamps=True,
                                            condition_on_previous_text=False,
                                            initial_prompt=self.prompt)
            if self.heard(" ".join(s.text for s in segs)) is not None:
                self.on_hit(audio)


class Listener(threading.Thread):
    BARE_S = 1.7  # a spotted utterance this short is just the name: start listening at once
    SEG_SILENCE_S = 0.35  # pause that ends an ambient utterance for the spotter

    def __init__(self, wake_word: str, threshold: float, on_wake, on_utterance, on_timeout,
                 spot_word: str | None = None, on_named=None, command_silence_s: float = 0.8):
        super().__init__(daemon=True, name="listener")
        self.model = None  # optional wake-word model (e.g. "hey_jarvis"); "" = spotter only
        if wake_word:
            import openwakeword
            from openwakeword.model import Model

            openwakeword.utils.download_models([wake_word])  # no-op once present
            self.model = Model(wakeword_models=[wake_word], inference_framework="onnx")
            self.key = next(iter(self.model.models))
        self.threshold = threshold
        self.on_wake, self.on_utterance, self.on_timeout = on_wake, on_utterance, on_timeout
        self.on_named = on_named or (lambda audio: on_wake())  # "<name> ..." spotted: verify + act
        self.q: queue.Queue[np.ndarray] = queue.Queue(maxsize=256)
        self.ep = Endpointer()
        self.mode = "hold"
        self._lock = threading.Lock()
        self._pcm = np.zeros(0, np.int16)
        self._cooldown = 0.0
        self.command_silence_s = command_silence_s
        self.seg = Endpointer()  # cuts ambient speech into utterances for the spotter
        self.seg.arm(None, silence_s=self.SEG_SILENCE_S, max_s=8.0)
        self._post: list[np.ndarray] = []  # audio since the last spotter submission
        self.spotter = Spotter(spot_word, self._spotted) if spot_word else None
        if self.spotter:
            self.spotter.start()

    # ---- control (any thread) --------------------------------------------------------------
    def feed(self, block: np.ndarray):
        """Called from the audio callback: never blocks."""
        try:
            self.q.put_nowait(block)
        except queue.Full:
            pass

    def listen_for_wake(self):
        with self._lock:
            if self.mode != "wake" and self.model:
                self.model.reset()
                self._pcm = np.zeros(0, np.int16)
            self.mode = "wake"

    def capture(self, start_timeout_s: float | None, silence_s: float = 0.8, skip_s: float = 0.0):
        with self._lock:
            self.ep.arm(start_timeout_s, silence_s, skip_s=skip_s)
            self.mode = "capture"

    def hold(self):
        with self._lock:
            self.mode = "hold"

    # ---- worker ------------------------------------------------------------------------------
    def run(self):
        while True:
            block = self.q.get()
            with self._lock:
                mode = self.mode
                event = self.ep.feed(block) if mode == "capture" else None
                if event:
                    self.mode = "hold"
            if mode == "wake":
                self._wake(block)
            elif event == "done":
                self.on_utterance(self.ep.audio())
            elif event == "timeout":
                self.on_timeout()

    def _spotted(self, audio: np.ndarray):  # spotter thread
        bare = len(audio) / SAMPLE_RATE <= self.BARE_S
        event = None
        with self._lock:
            if self.mode != "wake" or time.monotonic() < self._cooldown:
                return
            if bare:
                # listen now, starting with whatever was said while the spotter was checking
                self.ep.arm(5.0, self.command_silence_s)
                for block in list(self._post):
                    event = self.ep.feed(block)
                    if event:
                        break
                self.mode = "hold" if event else "capture"
            else:
                self.mode = "hold"
        self._cooldown = time.monotonic() + 1.5
        if not bare:
            self.on_named(audio)  # "<name> <command>": the accurate model confirms and runs it
        elif event == "done":
            self.on_utterance(self.ep.audio())  # the whole command was already said
        else:
            self.on_wake(True)

    def _wake(self, block: np.ndarray):
        if self.spotter:
            if self.seg.feed(block) == "done":
                self.spotter.submit(self.seg.audio())
                self.seg.arm(None, silence_s=self.SEG_SILENCE_S, max_s=8.0)
                self._post = []
            else:
                self._post.append(block)
                del self._post[:-125]  # keep ~4 s
        if not self.model:
            return
        self._wake_model(block)

    def _wake_model(self, block: np.ndarray):

        self._pcm = np.concatenate([self._pcm, (np.clip(block, -1, 1) * 32767).astype(np.int16)])
        while len(self._pcm) >= FRAME:
            frame, self._pcm = self._pcm[:FRAME], self._pcm[FRAME:]
            if self.model.predict(frame)[self.key] >= self.threshold and time.monotonic() > self._cooldown:
                self._cooldown = time.monotonic() + 1.5
                with self._lock:
                    if self.mode != "wake":
                        return
                    self.mode = "hold"
                self._pcm = np.zeros(0, np.int16)
                self.on_wake()
                return
