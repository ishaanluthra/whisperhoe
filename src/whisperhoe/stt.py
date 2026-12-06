"""faster-whisper wrapper. GPU first, CPU fallback."""

import ctypes
import glob
import importlib.util
import os
import re

import numpy as np
from faster_whisper.vad import VadOptions, get_speech_timestamps

from .audio import SAMPLE_RATE
from .config import Config

# whisper hallucinates these on near-silence (compared after stripping punctuation)
_HALLUCINATIONS = {"thank you", "thanks for watching", "thank you for watching", "you", "bye",
                   "hmm", "um", "uh", "mm", "ah", "oh", "subtitles by the amara org community"}
_MIN_PEAK = 0.02  # quieter than this is room noise, not speech
MAX_CHUNK_S = 20  # long speech is cut at pauses into independent pieces of at most this
_RUNAWAY = re.compile(r"(\b[\w']+\b)(?:\W+\1\b){3,}", re.UNICODE)  # same word 4+ times in a row


def _collapse_runaway(text: str) -> str:
    """Whisper loops ('jaaj jaaj jaaj ...') when it loses the thread; keep one copy."""
    return _RUNAWAY.sub(r"\1", text)


def _preload_cuda_libs():
    """ctranslate2 needs cuBLAS 12 + cuDNN 9; load the pip-wheel copies globally."""
    for pkg, prefixes in (("nvidia.cublas", ("libcublasLt.so", "libcublas.so")),
                          ("nvidia.cudnn", ("libcudnn.so",))):
        spec = importlib.util.find_spec(pkg)
        if not spec or not spec.submodule_search_locations:
            continue
        for base in spec.submodule_search_locations:
            for prefix in prefixes:
                for path in sorted(glob.glob(os.path.join(base, "lib", prefix + "*"))):
                    try:
                        ctypes.CDLL(path, mode=ctypes.RTLD_GLOBAL)
                    except OSError:
                        pass


class Transcriber:
    def __init__(self, cfg: Config):
        from faster_whisper import WhisperModel

        self.cfg = cfg
        self.hotwords = ""  # learned names, set by the app
        _preload_cuda_libs()
        self.model = None
        self.device = None
        for device, compute in (("cuda", "int8_float16"), ("cuda", "float16"), ("cpu", "int8")):
            try:
                self.model = WhisperModel(cfg.model, device=device, compute_type=compute)
                self.device = f"{device}/{compute}"
                break
            except Exception as exc:  # noqa: BLE001 - try next backend
                print(f"[stt] {device}/{compute} failed: {exc}")
        if self.model is None:
            raise RuntimeError("no usable whisper backend")
        self.transcribe(np.zeros(SAMPLE_RATE, dtype="float32"))  # warm-up

    def transcribe(self, audio: np.ndarray) -> str:
        if len(audio) < self.cfg.min_speech_s * SAMPLE_RATE or np.abs(audio).max() < _MIN_PEAK:
            return ""
        parts = (self._decode(chunk) for chunk in self._chunks(audio))
        text = _collapse_runaway(" ".join(p for p in parts if p)).strip()
        if text.lower().strip(" .,!?-") in _HALLUCINATIONS:
            return ""
        return text

    def _chunks(self, audio: np.ndarray) -> list[np.ndarray]:
        """Speech-only pieces cut at pauses, each <= MAX_CHUNK_S. Whisper degrades past ~30 s
        of continuous audio, so every piece is decoded on its own."""
        spans = get_speech_timestamps(audio, VadOptions(
            min_silence_duration_ms=300, speech_pad_ms=200, max_speech_duration_s=MAX_CHUNK_S))
        limit = MAX_CHUNK_S * SAMPLE_RATE
        groups: list[list[int]] = []
        for s in spans:
            if groups and s["end"] - groups[-1][0] <= limit:
                groups[-1][1] = s["end"]  # merge short neighbours into one piece
            else:
                groups.append([s["start"], s["end"]])
        return [audio[a:b] for a, b in groups]

    def _decode(self, chunk: np.ndarray) -> str:
        segments, _ = self.model.transcribe(
            chunk,
            language=self.cfg.language,
            beam_size=1,
            # default temperature fallback + compression check retry a looping decode
            temperature=(0.0, 0.2, 0.4),
            compression_ratio_threshold=2.4,
            log_prob_threshold=-1.0,
            repetition_penalty=1.1,
            max_new_tokens=300,  # bounds a runaway loop in time
            vad_filter=False,  # already cut
            condition_on_previous_text=False,
            initial_prompt=self.cfg.prompt or None,
            hotwords=self.hotwords or None,
        )
        return " ".join(s.text.strip() for s in segments).strip()
