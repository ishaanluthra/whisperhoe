"""Click what you name: OCR the active window, fuzzy-match the spoken text, click its centre.

The OCR engine (~150 MB) loads on first use and unloads after IDLE_UNLOAD_S of no use.
"""

import gc
import logging
import os
import subprocess
import threading
from dataclasses import dataclass

import numpy as np
from rapidfuzz import fuzz

from .commands.text import norm_phrase, skel

IDLE_UNLOAD_S = 1800  # stay warm: a cold OCR load made clicks feel stuck
MIN_SCORE = 80

_engine = None
_timer: threading.Timer | None = None
_lock = threading.Lock()


@dataclass
class Target:
    """Something clickable: its box on screen, its label, and (if from the accessibility tree)
    the element itself so it can be pressed without the mouse."""
    x: int
    y: int
    w: int
    h: int
    label: str
    ref: object = None

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2


def _a11y_elements() -> list:
    try:
        from . import a11y

        return a11y.elements()
    except Exception as exc:  # noqa: BLE001 - no tree / no bindings: OCR takes over
        print(f"[a11y] {exc!r}")
        return []


def rank(target: str, items: list[tuple[str, Target]]) -> list[tuple[float, Target]]:
    """Score labelled targets against the spoken words, best first."""
    target_n = norm_phrase(target)
    t_skel = skel(target)
    n_words = len(target_n.split())
    scored = []
    for text, t in items:
        s = _score(target_n, text, t_skel)
        cov = _coverage(target_n, text)
        if cov >= 50:
            s = max(s, cov + 30 - 0.02 * max(0, len(text.split()) - n_words))
        if s >= MIN_SCORE:
            scored.append((s, t))
    scored.sort(key=lambda st: -st[0])
    return scored


def locate(target: str, nth: int = 1) -> list[Target]:
    """Candidates for a spoken target: the accessibility tree first (instant, exact, knows icon
    names), OCR of the screen as the fallback. One entry = sure; several = ask which."""
    els = _a11y_elements()
    near: list[Target] = []
    if els:
        scored = rank(target, [(e.name, Target(e.x, e.y, e.w, e.h, e.name, e)) for e in els])
        if scored:
            best = scored[0][0]
            near = [t for s, t in scored if s >= best - 2]
    if not near:
        img, ox, oy = _active_shot()
        near = [Target(ox + x - 30, oy + y - 12, 60, 24, text) for x, y, text in find_all(img, target)]
    seen, unique = set(), []
    for t in sorted(near, key=lambda t: (t.center[1] // 24, t.center[0])):
        key = (t.center[0] // 20, t.center[1] // 20)
        if key not in seen:  # the same thing reported twice
            seen.add(key)
            unique.append(t)
    if nth != 1 or len(unique) <= 1:
        idx = nth - 1 if nth > 0 else len(unique) + nth
        return [unique[idx]] if 0 <= idx < len(unique) else []
    return unique


def activate(t: Target, button: int = 1, count: int = 1):
    """Press through the app when we can (exact, no mouse); otherwise click its centre."""
    if t.ref is not None and button == 1 and count == 1:
        from . import a11y

        if a11y.press(t.ref):
            return
    click_at(*t.center, button, count)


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
    geo = {}
    for line in out.split():
        key, _, val = line.partition("=")
        try:
            geo[key] = int(val)  # windows partly off-screen have negative X / Y
        except ValueError:
            pass
    return geo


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


_SYNONYMS = {"versus": "vs", "v": "vs", "and": "&", "number": "no"}
_STOP = {"the", "a", "an", "of", "on", "in", "to", "wala", "wali", "wale", "ka", "ki", "ke", "by",
         "from", "video", "videos", "song", "songs", "gana", "gane", "clip", "movie", "film",
         "channel", "official", "full", "wala", "vala", "vali", "ko", "se", "pe", "par"}


def _words_of(text: str) -> list[str]:
    return [_SYNONYMS.get(w, w) for w in norm_phrase(text).split() if w not in _STOP]


def _coverage(target_n: str, line: str) -> float:
    """0-100: how fully the spoken words appear in an on-screen line (order-free, fuzzy)."""
    want, have = _words_of(target_n), _words_of(line)
    if not want or not have:
        return 0.0
    found = sum(max(fuzz.ratio(w, h) for h in have) >= 85 for w in want)
    need = len(want) if len(want) <= 2 else max(2, -(-len(want) * 6 // 10))  # most words, not all
    if found < need:
        return 0.0
    return 100.0 * found / len(want)


def _rect(box) -> tuple[int, int, int, int]:
    b = np.asarray(box)
    x0, y0 = b.min(axis=0)
    x1, y1 = b.max(axis=0)
    return int(x0), int(y0), int(x1 - x0), int(y1 - y0)


def tiles(img: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Picture tiles (video thumbnails, Netflix posters) as (x, y, w, h), in reading order.

    Pictures stand out from the page background as big, busy rectangles; text and icons are
    small, and panels and buttons are flat. Works on light (YouTube) and dark (Netflix) pages.
    """
    h, w = img.shape[:2]
    small = img[::2, ::2].astype(np.int16)  # half size: 4x less work
    edge = np.concatenate([small[0], small[-1], small[:, 0], small[:, -1]])
    vals, counts = np.unique(edge // 8, axis=0, return_counts=True)
    bg = vals[counts.argmax()] * 8 + 4  # page background: most common border colour
    mask = (np.abs(small - bg).sum(axis=2) > 40).astype(np.uint8)
    import cv2  # comes with rapidocr

    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
    found = []
    for x, y, bw, bh, area in (stats[i] for i in range(1, n)):
        x, y, bw, bh = 2 * x, 2 * y, 2 * bw, 2 * bh
        if bw < 110 or bh < 70 or bw * bh > 0.5 * w * h or not 0.35 <= bw / bh <= 2.6:
            continue
        if 4 * area / (bw * bh) < 0.5 or img[y:y + bh, x:x + bw].std() < 25:
            continue
        found.append((int(x), int(y), int(bw), int(bh)))
    inside = lambda a, b: (a != b and a[0] >= b[0] and a[1] >= b[1] and  # noqa: E731
                           a[0] + a[2] <= b[0] + b[2] and a[1] + a[3] <= b[1] + b[3])
    found = [t for t in found if not any(inside(t, o) for o in found)]
    found.sort(key=lambda r: (r[1] // 40, r[0]))
    return found


def icons(img: np.ndarray, avoid: list[tuple[int, int, int, int]]) -> list[tuple[int, int]]:
    """Centres of small square-ish glyphs (toolbar / sidebar icons) not covered by `avoid` boxes."""
    import cv2

    small = img[::2, ::2].astype(np.int16)
    edge = np.concatenate([small[0], small[-1], small[:, 0], small[:, -1]])
    vals, counts = np.unique(edge // 8, axis=0, return_counts=True)
    bg = vals[counts.argmax()] * 8 + 4
    mask = (np.abs(small - bg).sum(axis=2) > 60).astype(np.uint8)
    mask = cv2.dilate(mask, np.ones((3, 3), np.uint8))  # join an icon's strokes into one blob
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out = []
    for x, y, bw, bh, _area in (stats[i] for i in range(1, n)):
        x, y, bw, bh = 2 * x, 2 * y, 2 * bw, 2 * bh
        if not (12 <= bw <= 64 and 12 <= bh <= 64 and 0.25 <= bw / bh <= 4):
            continue
        cx, cy = x + bw // 2, y + bh // 2
        if any(ax - 4 <= cx <= ax + aw + 4 and ay - 4 <= cy <= ay + ah + 4 for ax, ay, aw, ah in avoid):
            continue
        out.append((int(cx), int(cy)))
    return out


def _word_spots(target_n: str, pts) -> list[tuple[float, float, str]]:
    """Where in an OCR line the spoken words are. OCR glues neighbouring buttons into one line
    ("Subscribe Watch later Share Share"); clicking the line's middle hits the wrong one.
    Single-word targets: one spot per matching word. Longer ones: the matched words' centre."""
    want = _words_of(target_n)
    matched = [(t, b) for t, b in pts
               if want and _words_of(t) and max(fuzz.ratio(w, _words_of(t)[0]) for w in want) >= 85]
    if not matched:
        return []
    if len(want) == 1:
        return [(*b.mean(axis=0), t) for t, b in matched]
    allpts = np.concatenate([b for _, b in matched])
    return [(*allpts.mean(axis=0), " ".join(t for t, _ in matched))]


def find_in(img: np.ndarray, target: str, nth: int = 1) -> tuple[int, int, str] | None:
    """(x, y, matched text) of the nth best on-screen match, in image coordinates."""
    near = find_all(img, target)
    idx = nth - 1 if nth > 0 else len(near) + nth
    return near[idx] if 0 <= idx < len(near) else None


def find_all(img: np.ndarray, target: str) -> list[tuple[int, int, str]]:
    """All best-scoring OCR matches (x, y, text), in reading order."""
    res = _get_engine()(img, return_word_box=True)
    if not res.txts:
        return []
    target_n = norm_phrase(target)
    n_words = len(target_n.split())
    t_skel = skel(target)
    hits: list[tuple[float, int, int, str]] = []
    rects = [_rect(b) for b in res.boxes]

    def context(i: int) -> str:
        """The line plus the lines just below it (channel name, views) for title matching."""
        x, y, _, h = rects[i]
        below = [res.txts[j] for j, (jx, jy, _, _) in enumerate(rects)
                 if j != i and 0 < jy - y <= max(90, 4 * h) and abs(jx - x) < 400]
        return " ".join([res.txts[i], *below[:3]])

    for i, (line, box, words) in enumerate(zip(res.txts, res.boxes, res.word_results)):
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
        cov = _coverage(target_n, line)
        if cov >= 50 and len(_words_of(target_n)) >= 2:  # context only adds to a matching line
            cov = max(cov, _coverage(target_n, context(i)) - 5)
        if cov >= 50:  # titles: most spoken words appear in the line (or just under it)
            score = cov + 30 - 0.02 * max(0, len(line.split()) - n_words)
            for cx, cy, text in _word_spots(target_n, pts) or [(*np.asarray(box).mean(axis=0), line)]:
                hits.append((score, int(cx), int(cy), text))
    if not hits:
        return []
    best = max(h[0] for h in hits)
    near = sorted((h for h in hits if h[0] >= best - 2), key=lambda h: (h[2] // 24, h[1]))
    return [(h[1], h[2], h[3]) for h in near]


def _overlay_rect() -> tuple[int, int, int, int] | None:
    """Our own orb, so its caption is never mistaken for a button."""
    ids = subprocess.run(["xdotool", "search", "--class", "^whisperhoe$"],
                         capture_output=True, text=True, timeout=3).stdout.split()
    rects = [g for i in ids if (g := _geometry(i)) and g.get("WIDTH", 0) > 50 and "X" in g and "Y" in g]
    g = rects[0] if rects else None
    return (g["X"], g["Y"], g["WIDTH"], g["HEIGHT"]) if g else None


def _active_shot() -> tuple[np.ndarray, int, int]:
    """Screenshot of the active window with our orb blanked out, plus its screen offset."""
    sw, sh = screen_size()
    g = _geometry()
    x, y, w, h = 0, 0, sw, sh  # no usable active window: use the whole screen
    if {"X", "Y", "WIDTH", "HEIGHT"} <= g.keys():
        x0, y0 = max(0, g["X"]), max(0, g["Y"])  # only the part that is actually on screen
        x1, y1 = min(sw, g["X"] + g["WIDTH"]), min(sh, g["Y"] + g["HEIGHT"])
        if x1 - x0 >= 50 and y1 - y0 >= 50:
            x, y, w, h = x0, y0, x1 - x0, y1 - y0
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


def click_tile(nth: int, button: int = 1, count: int = 1) -> str:
    """Click the nth picture tile (video / poster) in reading order; nth=-1 is the last."""
    img, x, y = _active_shot()
    found = tiles(img)
    idx = nth - 1 if nth > 0 else len(found) + nth
    if not 0 <= idx < len(found):
        return f"Couldn't find video {nth} on screen" if found else "Couldn't find any videos on screen"
    tx, ty, tw, th = found[idx]
    click_at(x + tx + tw // 2, y + ty + th // 2, button, count)
    return f"Opened video {nth if nth > 0 else len(found)}"


def click_text(target: str, nth: int = 1, button: int = 1, count: int = 1,
               fallback_url: str | None = None) -> str:
    img, x, y = _active_shot()
    hit = find_in(img, target, nth)
    if not hit and fallback_url:  # not on screen: search for it instead
        subprocess.Popen(["xdg-open", fallback_url], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return f"Searching YouTube for {target}"
    if not hit:
        return f"Couldn't find {target} on screen"
    px, py, text = hit
    click_at(x + px, y + py, button, count)
    return f"Click: {text}"


def targets(limit: int = 90) -> list[Target]:
    """Everything clickable in the active window, in reading order: accessibility elements when
    the app has a tree, otherwise text, picture tiles and icons found in a screenshot."""
    els = _a11y_elements()
    if len(els) >= 3:
        found = [Target(e.x, e.y, e.w, e.h, e.name, e) for e in els]
        found.sort(key=lambda t: (t.center[1] // 24, t.center[0]))
        return found[:limit]
    img, x, y = _active_shot()
    pics = tiles(img)
    found = [Target(x + tx, y + ty, tw, th, "video") for tx, ty, tw, th in pics]
    text_boxes: list[tuple[int, int, int, int]] = []
    res = _get_engine()(img)
    for text, box in zip(res.txts or (), res.boxes if res.boxes is not None else ()):
        bx, by, bw, bh = _rect(box)
        cx, cy = bx + bw // 2, by + bh // 2
        in_pic = any(tx <= cx <= tx + tw and ty <= cy <= ty + th for tx, ty, tw, th in pics)
        if len(text.strip()) < 2 or in_pic:  # artwork text inside a thumbnail: the tile covers it
            continue
        found.append(Target(x + bx, y + by, bw, bh, text))
        text_boxes.append((bx, by, bw, bh))
    found += [Target(x + ix - 10, y + iy - 10, 20, 20, "icon") for ix, iy in icons(img, pics + text_boxes)]
    found.sort(key=lambda t: (t.center[1] // 24, t.center[0]))
    return found[:limit]
