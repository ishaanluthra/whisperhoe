"""Click what you name: OCR the active window, fuzzy-match the spoken text, click its centre.

The OCR engine (~150 MB) loads on first use and unloads after IDLE_UNLOAD_S of no use.
"""

import gc
import logging
import os
import subprocess
import threading

import numpy as np
from rapidfuzz import fuzz

from .commands.text import norm_phrase, skel

IDLE_UNLOAD_S = 90
MIN_SCORE = 80

_engine = None
_timer: threading.Timer | None = None
_lock = threading.Lock()


def _get_engine():
    global _engine, _timer
    with _lock:
        if _engine is None:
            logging.getLogger("RapidOCR").setLevel(logging.ERROR)
            from rapidocr import RapidOCR

            _engine = RapidOCR(params={
                "Global.use_cls": False,  # no rotated text on screens
                "Det.limit_side_len": 960, "Det.limit_type": "max",  # ~2x faster than full size
                "EngineConfig.onnxruntime.intra_op_num_threads": 6,
                "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            })
        if _timer:
            _timer.cancel()
        _timer = threading.Timer(IDLE_UNLOAD_S, _unload)
        _timer.daemon = True
        _timer.start()
        return _engine


def _unload():
    global _engine
    with _lock:
        _engine = None
    gc.collect()


def _geometry(window: str | None = None) -> dict[str, int]:
    """X/Y/WIDTH/HEIGHT of a window id, or of the active window."""
    cmd = (["getwindowgeometry", "--shell", window] if window
           else ["getactivewindow", "getwindowgeometry", "--shell"])
    out = subprocess.run(["xdotool", *cmd], capture_output=True, text=True, timeout=3).stdout
    return {k: int(v) for k, _, v in (ln.partition("=") for ln in out.split()) if v.isdigit()}


def _grab(x: int, y: int, w: int, h: int) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-draw_mouse", "0", "-f", "x11grab", "-video_size",
         f"{w}x{h}", "-i", f"{os.environ.get('DISPLAY', ':0')}+{x},{y}", "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, timeout=10).stdout
    return np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 3).copy()  # copy: writable


def _score(target: str, cand: str, t_skel: str) -> float:
    spelled = fuzz.ratio(target, norm_phrase(cand))
    c_skel = skel(cand)
    # the phonetic key is loose; trust it only for longer targets
    phonetic = fuzz.ratio(t_skel, c_skel) * 0.97 if len(t_skel) >= 4 and c_skel else 0
    return max(spelled, phonetic)


def find_in(img: np.ndarray, target: str, nth: int = 1) -> tuple[int, int, str] | None:
    """(x, y, matched text) of the nth best on-screen match, in image coordinates."""
    res = _get_engine()(img, return_word_box=True)
    if not res.txts:
        return None
    target_n = norm_phrase(target)
    n_words = len(target_n.split())
    t_skel = skel(target)
    hits: list[tuple[float, int, int, str]] = []
    for line, box, words in zip(res.txts, res.boxes, res.word_results):
        pts = [(w[0], np.array(w[2])) for w in words if w[2] is not None]
        if len(pts) >= n_words > 0:  # slide a window of the target's word count over the line
            for i in range(len(pts) - n_words + 1):
                span = pts[i:i + n_words]
                text = " ".join(t for t, _ in span)
                s = _score(target_n, text, t_skel)
                if s >= MIN_SCORE:
                    allpts = np.concatenate([b for _, b in span])
                    cx, cy = allpts.mean(axis=0)
                    hits.append((s, int(cx), int(cy), text))
        else:
            s = _score(target_n, line, t_skel)
            if s >= MIN_SCORE:
                cx, cy = np.asarray(box).mean(axis=0)
                hits.append((s, int(cx), int(cy), line))
    if not hits:
        return None
    best = max(h[0] for h in hits)
    near = sorted((h for h in hits if h[0] >= best - 6), key=lambda h: (h[2] // 24, h[1]))
    idx = nth - 1 if nth > 0 else len(near) + nth
    if not 0 <= idx < len(near):
        return None
    return near[idx][1], near[idx][2], near[idx][3]


def _overlay_rect() -> tuple[int, int, int, int] | None:
    """Our own orb, so its caption is never mistaken for a button."""
    ids = subprocess.run(["xdotool", "search", "--class", "^whisperhoe$"],
                         capture_output=True, text=True, timeout=3).stdout.split()
    rects = [g for i in ids if (g := _geometry(i)) and g.get("WIDTH", 0) > 50]
    g = rects[0] if rects else None
    return (g["X"], g["Y"], g["WIDTH"], g["HEIGHT"]) if g else None


def _active_shot() -> tuple[np.ndarray, int, int]:
    """Screenshot of the active window with our orb blanked out, plus its screen offset."""
    g = _geometry()
    x, y, w, h = g["X"], g["Y"], g["WIDTH"], g["HEIGHT"]
    img = _grab(x, y, w, h)
    ov = _overlay_rect()
    if ov:
        ox, oy, ow, oh = ov
        img[max(0, oy - y):max(0, oy - y + oh), max(0, ox - x):max(0, ox - x + ow)] = 0
    return img, x, y


def click_at(x: int, y: int, button: int = 1, count: int = 1):
    subprocess.run(["xdotool", "mousemove", str(x), str(y), "click", "--repeat", str(count),
                    "--delay", "90", str(button)], capture_output=True, timeout=3)


def screen_size() -> tuple[int, int]:
    w, h = subprocess.run(["xdotool", "getdisplaygeometry"], capture_output=True, text=True,
                          timeout=3).stdout.split()
    return int(w), int(h)


def click_text(target: str, nth: int = 1, button: int = 1, count: int = 1) -> str:
    img, x, y = _active_shot()
    hit = find_in(img, target, nth)
    if not hit:
        return f"Couldn't find {target} on screen"
    px, py, text = hit
    click_at(x + px, y + py, button, count)
    return f"Click: {text}"


def targets(limit: int = 60) -> list[tuple[int, int, str]]:
    """Every readable thing in the active window, in reading order: (screen x, screen y, text)."""
    img, x, y = _active_shot()
    res = _get_engine()(img)
    if not res.txts:
        return []
    found = []
    for text, box in zip(res.txts, res.boxes):
        if len(text.strip()) < 2:
            continue
        cx, cy = np.asarray(box).mean(axis=0)
        found.append((x + int(cx), y + int(cy), text))
    found.sort(key=lambda t: (t[1] // 24, t[0]))
    return found[:limit]
