"""Always-open mic stream with a short pre-roll so the first syllable is never clipped."""

import collections
import threading

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000
BLOCK = 512  # 32 ms


class Recorder:
    def __init__(self, on_level, device=None, preroll_s: float = 0.3, on_block=None):
        self._on_level = on_level
        self._on_block = on_block  # every block, always (hands-free listener)
        self._lock = threading.Lock()
        self._chunks: list[np.ndarray] = []
        self._active = False
        self._preroll = collections.deque(maxlen=max(1, int(preroll_s * SAMPLE_RATE / BLOCK)))
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="float32",
            blocksize=BLOCK,
            device=device,
            callback=self._callback,
        )

    def open(self):
        self._stream.start()

    def close(self):
        self._stream.stop()
        self._stream.close()

    def _callback(self, indata, frames, time_info, status):
        block = indata[:, 0].copy()
        with self._lock:
            if self._active:
                self._chunks.append(block)
            else:
                self._preroll.append(block)
            active = self._active
        if self._on_block:
            self._on_block(block)
        if active:
            self._on_level(float(np.sqrt(np.mean(block * block))))

    def begin(self):
        with self._lock:
            self._chunks = list(self._preroll)
            self._active = True

    def end(self) -> np.ndarray:
        with self._lock:
            self._active = False
            chunks, self._chunks = self._chunks, []
        if not chunks:
            return np.zeros(0, dtype="float32")
        return np.concatenate(chunks)
