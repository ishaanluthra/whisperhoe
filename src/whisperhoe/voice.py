"""Spoken replies: local neural TTS (piper), cached, interruptible.

say() replaces whatever is being spoken; stop() cuts it off instantly (a hotkey press barges in).
Audio levels are reported while speaking so the orb can pulse with the voice.
"""

import queue
import threading
from pathlib import Path

import numpy as np
import sounddevice as sd

VOICES = Path.home() / ".local" / "share" / "whisperhoe" / "voices"
BLOCK = 1024  # ~46 ms at 22 kHz: stop() latency and level update rate
CACHE_MAX = 64


_CHIMES: dict[str, np.ndarray] = {}


def _tone(freqs: tuple[float, ...], note_s: float = 0.075, rate: int = 24000) -> np.ndarray:
    parts = []
    for f in freqs:
        t = np.arange(int(rate * note_s)) / rate
        env = np.minimum(1, t / 0.006) * np.exp(-t * 18)  # quick attack, soft decay
        parts.append((np.sin(2 * np.pi * f * t) + 0.25 * np.sin(4 * np.pi * f * t)) * env * 0.16)
    return np.concatenate(parts).astype(np.float32)


def chime(kind: str = "on"):
    """Soft cue (non-blocking): 'on' rises when listening starts, 'off' falls when it stops."""
    if kind not in _CHIMES:
        _CHIMES[kind] = _tone((660, 880, 1320) if kind == "on" else (1320, 880, 660))
    try:
        sd.play(_CHIMES[kind], 24000)
    except Exception:  # noqa: BLE001
        pass


class Voice:
    def __init__(self, name: str, on_level, on_speaking):
        from piper import PiperVoice

        self.voice = PiperVoice.load(str(VOICES / f"{name}.onnx"))
        self.on_level = on_level
        self.on_speaking = on_speaking
        self._cache: dict[str, tuple[np.ndarray, int]] = {}
        self._q: queue.Queue[str] = queue.Queue()
        self._stop = threading.Event()
        threading.Thread(target=self._loop, daemon=True, name="voice").start()

    def say(self, text: str):
        if text:
            self.stop()
            self._q.put(text)

    def stop(self):
        self._stop.set()
        while not self._q.empty():
            self._q.get_nowait()

    def _synth(self, text: str) -> tuple[np.ndarray, int]:
        hit = self._cache.get(text)
        if hit is None:
            chunks = list(self.voice.synthesize(text))
            audio = np.frombuffer(b"".join(c.audio_int16_bytes for c in chunks), dtype=np.int16)
            hit = (audio, chunks[0].sample_rate if chunks else 22050)
            if len(self._cache) >= CACHE_MAX:
                self._cache.pop(next(iter(self._cache)))
            self._cache[text] = hit  # replies repeat a lot: second time is instant
        return hit

    def _loop(self):
        while True:
            text = self._q.get()
            self._stop.clear()
            try:
                audio, rate = self._synth(text)
                if self._stop.is_set() or not len(audio):
                    continue
                self.on_speaking(True)
                with sd.OutputStream(samplerate=rate, channels=1, dtype="int16") as out:
                    for i in range(0, len(audio), BLOCK):
                        if self._stop.is_set():
                            break
                        block = audio[i:i + BLOCK]
                        out.write(block)
                        self.on_level(min(1.0, float(np.sqrt(np.mean((block / 32768.0) ** 2))) * 6))
            except Exception as exc:  # noqa: BLE001 - never take the app down for audio
                print(f"[voice] {exc!r}")
            finally:
                self.on_speaking(False)
