"""Orb overlay (Qt): a dark glass lens with a living aura inside.

Three soft colour blobs drift inside the lens and blend additively, like a mesh gradient. They
swell with your voice, swirl while thinking and pulse while speaking. Every visual is a cached
sprite blit, so it stays cheap. Always on top, never takes focus; drag to move, right-click or
hover x to quit. The backend talks to it through Bridge signals (thread-safe).
"""

import json
import math
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QConicalGradient, QFont, QFontMetrics,
                           QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QRadialGradient, QRegion)
from PySide6.QtWidgets import QApplication, QMenu, QWidget
from Xlib import X, display

W, H = 340, 400
CX, CY = W // 2, 170
D = 130  # lens radius at full size
IDLE_SCALE = 0.34
PILL = QRectF(30, 334, W - 60, 46)
POS_FILE = Path.home() / ".config" / "whisperhoe" / "overlay.json"
BG = QColor(6, 7, 11)
BLOB = 100  # blob sprite radius

# state -> (aura colours, brightness, drift speed, drift reach, voice-line alpha)
STATES = {
    "loading":    (((60, 80, 200), (0, 140, 170), (110, 70, 210)), 0.35, 0.25, 0.8, 0.0),
    "idle":       (((70, 90, 255), (0, 190, 220), (140, 80, 255)), 0.6, 0.35, 0.9, 0.0),
    "listening":  (((0, 220, 255), (90, 120, 255), (170, 90, 255)), 1.0, 0.9, 1.0, 0.85),
    "thinking":   (((150, 90, 255), (255, 90, 190), (80, 140, 255)), 0.95, 2.6, 1.15, 0.2),
    "speaking":   (((0, 230, 200), (80, 170, 255), (200, 140, 255)), 1.0, 0.8, 1.0, 0.7),
    "confirming": (((255, 170, 60), (255, 100, 120), (255, 210, 140)), 0.95, 0.5, 0.9, 0.4),
    "error":      (((255, 70, 80), (255, 120, 60), (180, 40, 80)), 0.9, 0.3, 0.8, 0.0),
}
# blob orbits: (x freq, y freq, phase, voice weight)
ORBITS = ((0.7, 0.9, 0.0, 1.0), (1.1, 0.6, 2.1, 0.7), (0.5, 1.3, 4.2, 0.45))


class Bridge(QObject):
    """Backend-facing UI object. Methods are safe to call from any thread."""

    state_changed = Signal(str)
    level_changed = Signal(float)
    note_changed = Signal(str, str, float)
    quit_requested = Signal()
    move_requested = Signal(float, float)
    grid_changed = Signal(int, int, int, int)
    hints_changed = Signal(list)
    flash_changed = Signal(int, int, int, int)
    log_added = Signal(str, str)
    view_changed = Signal(str, bool)

    def state(self, s): self.state_changed.emit(s)
    def level(self, v): self.level_changed.emit(float(v))
    def note(self, label, text, seconds): self.note_changed.emit(label, text, float(seconds))
    def move(self, fx, fy): self.move_requested.emit(float(fx), float(fy))
    def grid(self, x, y, w, h): self.grid_changed.emit(int(x), int(y), int(w), int(h))
    def hints(self, items): self.hints_changed.emit(list(items))
    def flash(self, x, y, w, h): self.flash_changed.emit(int(x), int(y), int(w), int(h))
    def log(self, kind, text): self.log_added.emit(kind, text)
    def view(self, name, on): self.view_changed.emit(name, bool(on))


def compositor_running() -> bool:
    try:
        d = display.Display()
        owner = d.get_selection_owner(d.intern_atom("_NET_WM_CM_S0"))
        d.close()
        return owner not in (X.NONE, 0)
    except Exception:  # noqa: BLE001
        return False


def _ease(cur, target, dt, tau):
    return cur + (target - cur) * (1 - math.exp(-dt / tau))


def _radial(size: int, stops) -> QPixmap:
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    c = size / 2
    grad = QRadialGradient(QPointF(c, c), c)
    for pos, color in stops:
        grad.setColorAt(pos, color)
    q = QPainter(pix)
    q.setRenderHint(QPainter.Antialiasing)
    q.setPen(Qt.NoPen)
    q.setBrush(grad)
    q.drawEllipse(QPointF(c, c), c, c)
    q.end()
    return pix


class Overlay(QWidget):
    def __init__(self, bridge: Bridge):
        super().__init__()
        self.bridge = bridge
        self.composited = compositor_running()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool |
                            Qt.BypassWindowManagerHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        if self.composited:
            self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setMouseTracking(True)
        self.resize(W, H)

        self.state = "loading"
        self.weights = {s: 0.0 for s in STATES}  # cross-fade between state palettes
        self.weights["loading"] = 1.0
        _, self.bright, self.speed, self.reach, self.line = STATES["loading"]
        self.think = self.confirm = 0.0  # accent weights
        self.g = IDLE_SCALE
        self.lv = self.lv_in = self.lv_t = 0.0
        self.phase = 0.0  # integrated drift phase, so speed changes never jump
        self.t = 0.0
        self.spin = 0.0
        self.pill_a = 0.0
        self.pill = ("", "")
        self.pill_until = 0.0  # 0 = persistent
        self._typed = 0.0
        self.hover = False
        self._drag = None
        self._moved = False
        self._mask_key = None
        self._interval = 16
        self._dirty = QRect(0, 0, W, H)

        # sprites, built once
        self._blobs = {s: [_radial(2 * BLOB, ((0.0, QColor(*c, 255)), (0.45, QColor(*c, 140)),
                                               (1.0, QColor(*c, 0)))) for c in cols]
                       for s, (cols, *_rest) in STATES.items()}
        self._vignette = _radial(2 * D, ((0.0, QColor(0, 0, 0, 0)), (0.62, QColor(0, 0, 0, 0)),
                                         (1.0, QColor(BG.red(), BG.green(), BG.blue(), 235))))
        self._spec = _radial(2 * D, ((0.0, QColor(255, 255, 255, 46)), (1.0, QColor(255, 255, 255, 0))))
        self._lens = QPainterPath()
        self._lens.addEllipse(QPointF(0, 0), D - 1, D - 1)
        rim = QLinearGradient(QPointF(0, -D), QPointF(0, D))
        rim.setColorAt(0.0, QColor(255, 255, 255, 70))
        rim.setColorAt(0.5, QColor(255, 255, 255, 12))
        rim.setColorAt(1.0, QColor(255, 255, 255, 30))
        self._rim = QPen(QBrush(rim), 1.2)
        n = 64
        self._wave = [(math.cos(a), math.sin(a), a * 3, a * 5, a * 7)
                      for a in (2 * math.pi * i / n for i in range(n))]
        pill = QPainterPath()
        pill.addRoundedRect(PILL.adjusted(-1, -1, 1, 1), 17, 17)
        self._pill_region = QRegion(pill.toFillPolygon().toPolygon())
        self._f_label = QFont("JetBrainsMono Nerd Font")
        self._f_label.setPixelSize(9)
        self._f_label.setBold(True)
        self._f_label.setLetterSpacing(QFont.AbsoluteSpacing, 1.8)
        self._f_text = QFont("Sans")
        self._f_text.setPixelSize(14)
        self._fm_text = QFontMetrics(self._f_text)
        self.full = False
        self.feed: deque = deque(maxlen=60)  # (time, kind, text) for the fullscreen view
        self._f_big = QFont("Sans")
        self._f_big.setPixelSize(22)
        self._f_big_label = QFont("JetBrainsMono Nerd Font")
        self._f_big_label.setPixelSize(13)
        self._f_big_label.setBold(True)
        self._f_big_label.setLetterSpacing(QFont.AbsoluteSpacing, 2.4)
        self._f_feed = QFont("Sans")
        self._f_feed.setPixelSize(16)
        self._fm_feed = QFontMetrics(self._f_feed)

        self._place()
        bridge.state_changed.connect(self.on_state)
        bridge.level_changed.connect(self.on_level)
        bridge.note_changed.connect(self.on_note)
        bridge.move_requested.connect(self.on_move)
        bridge.view_changed.connect(self.on_view)
        bridge.log_added.connect(self.on_log)

        self.clock = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start(self._interval)
        self.raiser = QTimer(self)  # keep above windows the WM raises later
        self.raiser.timeout.connect(self.raise_)
        self.raiser.start(1500)
        self._apply_mask()
        self.show()

    # ---- placement -------------------------------------------------------------------------
    def _place(self):
        geo = QApplication.primaryScreen().availableGeometry()
        x, y = geo.center().x() - W // 2, geo.bottom() - H + 20
        self.anchor = None  # (fx, fy) in 0..1 when placed by voice, None when dragged
        try:
            data = json.loads(POS_FILE.read_text())
            if "fx" in data:
                self.anchor = (float(data["fx"]), float(data["fy"]))
            else:
                x, y = int(data["x"]), int(data["y"])
        except (OSError, ValueError, KeyError):
            pass
        self.ax, self.ay = self.anchor or (0.5, 1.0)
        self.move(x, y)

    def _save_pos(self):
        data = ({"fx": self.anchor[0], "fy": self.anchor[1]} if self.anchor
                else {"x": self.x(), "y": self.y()})
        try:
            POS_FILE.parent.mkdir(parents=True, exist_ok=True)
            POS_FILE.write_text(json.dumps(data))
        except OSError:
            pass

    def _follow(self):
        """Keep the orb at its anchor, inset by its current size so it never leaves the screen."""
        geo = QApplication.primaryScreen().availableGeometry()
        r, m = D * self.g, 18
        down = r + (PILL.bottom() - CY - r) * self.pill_a  # the caption hangs below the lens
        left, right = geo.left() + m + r, geo.right() - m - r
        top, bottom = geo.top() + m + r, geo.bottom() - m - down
        x = int(left + (right - left) * self.ax) - CX
        y = int(top + (bottom - top) * self.ay) - CY
        if (x, y) != (self.x(), self.y()):
            self.move(x, y)

    # ---- backend events --------------------------------------------------------------------
    def on_state(self, s: str):
        self.state = s if s in STATES else "idle"
        if s in ("idle", "loading") and self.pill_until == 0.0:
            self.pill_until = time.monotonic() + 0.3  # drop persistent prompts
        if s == "loading":
            self.on_note("", "Waking up...", 0)

    def on_level(self, v: float):
        self.lv_in, self.lv_t = v, time.monotonic()

    def on_note(self, label: str, text: str, seconds: float):
        self.pill = (label.upper(), text)
        self.pill_until = time.monotonic() + seconds if seconds else 0.0
        self._typed = 0.0

    # ---- fullscreen "Jarvis" view ---------------------------------------------------------------
    def on_view(self, name: str, on: bool):
        if name != "fullscreen" or on == self.full:
            return
        self.full = on
        if on:
            self.setGeometry(QApplication.primaryScreen().geometry())
            self.clearMask()
        else:
            self.resize(W, H)
            self._mask_key = None
            self._place()
            self._apply_mask()
        self.update()

    def on_log(self, kind: str, text: str):
        self.feed.appendleft((time.time(), kind, " ".join(text.split())))
        if self.full:
            self.update(self._feed_rect())

    def _feed_rect(self) -> QRect:
        return QRect(int(self.width() * 0.56), 0, int(self.width() * 0.44), self.height())

    def _paint_full(self, p: QPainter, ev):
        w, h = self.width(), self.height()
        p.fillRect(ev.rect(), QColor(5, 6, 10))
        cx, cy, k = int(w * 0.28), int(h * 0.46), min(w, h) * 0.30 / D  # big lens on the left
        p.save()
        p.translate(cx, cy)
        p.scale(k, k)
        self._lens_paint(p)
        p.restore()
        p.setFont(self._f_big_label)
        p.setPen(self._accent(0.9))
        p.drawText(QRect(cx - 400, int(cy + D * k + 30), 800, 30), Qt.AlignCenter,
                   (self.pill[0] or self.state).upper())
        p.setFont(self._f_big)
        p.setPen(QColor(236, 239, 245))
        p.drawText(QRect(cx - 420, int(cy + D * k + 64), 840, 90), Qt.AlignHCenter | Qt.TextWordWrap,
                   self.pill[1][:int(self._typed)] if self.pill_a > 0.02 else "")
        x0, col = int(w * 0.58), int(w * 0.36)  # header + activity feed on the right
        p.setFont(self._f_big_label)
        p.setPen(QColor(140, 150, 175))
        p.drawText(QRect(x0, 40, col, 24), Qt.AlignLeft | Qt.AlignVCenter, "YOYO  \u00b7  ACTIVITY")
        p.drawText(QRect(x0, 40, col, 24), Qt.AlignRight | Qt.AlignVCenter, time.strftime("%-I:%M %p"))
        from .panel import KIND_STYLE

        y = 84
        for t, kind, text in self.feed:
            tr = self._fm_feed.boundingRect(QRect(0, 0, col - 24, 2000), Qt.TextWordWrap, text)
            rh = min(tr.height(), 8 * self._fm_feed.lineSpacing()) + 30
            if y + rh > h - 40:
                break
            color, label = KIND_STYLE.get(kind, KIND_STYLE["info"])
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(*color))
            p.drawEllipse(x0, y + 6, 8, 8)
            p.setFont(self._f_label)
            p.setPen(QColor(*color, 220))
            p.drawText(QRect(x0 + 18, y, 200, 20), Qt.AlignLeft | Qt.AlignVCenter, label)
            p.setPen(QColor(120, 128, 145))
            p.drawText(QRect(x0, y, col, 20), Qt.AlignRight | Qt.AlignVCenter,
                       time.strftime("%-I:%M", time.localtime(t)))
            p.setFont(self._f_feed)
            p.setPen(QColor(232, 236, 244))
            p.drawText(QRect(x0 + 18, y + 22, col - 24, rh - 26), Qt.TextWordWrap, text)
            y += rh
        p.setFont(self._f_label)
        p.setPen(QColor(110, 118, 135))
        p.drawText(QRect(0, h - 34, w, 20), Qt.AlignCenter,
                   "say \u201cexit fullscreen\u201d  \u00b7  right-click for menu")

    def on_move(self, fx: float, fy: float):
        self.anchor = (fx, fy)
        self._save_pos()

    # ---- frame loop ------------------------------------------------------------------------
    def tick(self):
        now = time.monotonic()
        dt = min(0.05, now - self.clock)
        self.clock = now
        self.t += dt

        _, bright, speed, reach, line = STATES[self.state]
        for s in self.weights:  # fast, smooth palette cross-fade
            self.weights[s] = _ease(self.weights[s], 1.0 if s == self.state else 0.0, dt, 0.14)
        self.bright = _ease(self.bright, bright, dt, 0.14)
        self.speed = _ease(self.speed, speed, dt, 0.25)
        self.reach = _ease(self.reach, reach, dt, 0.25)
        self.line = _ease(self.line, line, dt, 0.12)
        self.think = _ease(self.think, 1.0 if self.state == "thinking" else 0.0, dt, 0.12)
        self.confirm = _ease(self.confirm, 1.0 if self.state == "confirming" else 0.0, dt, 0.15)
        self.phase += self.speed * dt
        self.spin = (self.spin + 300 * dt) % 360

        active = self.state != "idle"
        self.g = _ease(self.g, 1.0 if active or self.pill_a > 0.05 else IDLE_SCALE, dt, 0.11)
        if now - self.lv_t > 0.12:
            self.lv_in = 0.0
        voiced = self.state in ("listening", "speaking")
        tau = 0.03 if self.lv_in > self.lv else 0.16  # fast attack, slow release
        self.lv = _ease(self.lv, self.lv_in if voiced else 0.0, dt, tau)

        want_pill = bool(self.pill[1] or self.pill[0]) and (
            self.pill_until == 0.0 or now < self.pill_until)
        self.pill_a = _ease(self.pill_a, 1.0 if want_pill else 0.0, dt, 0.1)
        typing = self._typed < len(self.pill[1])
        if typing:
            self._typed += dt * 70  # characters per second

        if self.full:  # fullscreen: repaint the lens and caption area at ~30 fps
            w, h = self.width(), self.height()
            side = int(min(w, h) * 0.30 * 1.15)
            cx, cy = int(w * 0.28), int(h * 0.46)
            self.update(QRect(cx - side, cy - side, 2 * side, 2 * side + 180))
            if int(now) != int(now - dt):  # header clock
                self.update(QRect(int(w * 0.56), 0, int(w * 0.44), 80))
            if self._interval != 33:
                self._interval = 33
                self.timer.setInterval(33)
            return
        if self.anchor:  # glide toward the spoken position
            self.ax = _ease(self.ax, self.anchor[0], dt, 0.2)
            self.ay = _ease(self.ay, self.anchor[1], dt, 0.2)
            self._follow()
        self._apply_mask()

        r = int(D * self.g) + 3
        dirty = QRect(CX - r, CY - r, 2 * r, 2 * r)
        if self.pill_a > 0.02:
            dirty = dirty.united(PILL.toAlignedRect().adjusted(-2, -12, 2, 2))
        self.update(dirty.united(self._dirty))  # also repaint where the orb just was
        self._dirty = dirty
        # full rate while anything moves noticeably; a settled idle lens needs few frames
        busy = (active or typing or self.pill_a > 0.02 or abs(self.g - IDLE_SCALE) > 0.004 or
                (self.anchor and (abs(self.ax - self.anchor[0]) > 0.002 or
                                  abs(self.ay - self.anchor[1]) > 0.002)))
        want = 16 if busy else 50
        if want != self._interval:
            self._interval = want
            self.timer.setInterval(want)

    def _apply_mask(self):
        r = int(D * self.g) + 1
        pill_on = self.pill_a > 0.02
        key = (r, pill_on)
        if key == self._mask_key:
            return
        self._mask_key = key
        region = QRegion(QRect(CX - r, CY - r, 2 * r, 2 * r), QRegion.Ellipse)
        if pill_on:
            region = region.united(self._pill_region)
        self.setMask(region)

    # ---- painting --------------------------------------------------------------------------
    def _accent(self, a: float) -> QColor:
        cols = [(STATES[s][0][0], w) for s, w in self.weights.items() if w > 0.01]
        tot = sum(w for _, w in cols) or 1
        r, g, b = (sum(c[i] * w for c, w in cols) / tot for i in range(3))
        return QColor(int(r), int(g), int(b), max(0, min(255, int(a * 255))))

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing |
                         QPainter.SmoothPixmapTransform)
        if self.full:
            self._paint_full(p, ev)
            return
        if self.composited:
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.fillRect(ev.rect(), Qt.transparent)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        else:
            p.fillRect(ev.rect(), BG)
        p.translate(CX, CY)
        p.save()
        p.scale(self.g, self.g)
        self._lens_paint(p)
        p.restore()
        if self.hover:
            self._close_button(p)
        p.resetTransform()
        if self.pill_a > 0.02:
            self._pill(p)

    def _voice_path(self, radius: float, amp: float, ph: float) -> QPainterPath:
        pts = []
        for c, sn, a3, a5, a7 in self._wave:
            r = radius + amp * (math.sin(a3 + ph * 1.7) * 0.55 + math.sin(a5 - ph * 2.3) * 0.3 +
                                math.sin(a7 + ph * 3.1) * 0.15)
            pts.append(QPointF(c * r, sn * r))
        mid = lambda a, b: QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)  # noqa: E731
        path = QPainterPath(mid(pts[-1], pts[0]))
        n = len(pts)
        for i in range(n):
            path.quadTo(pts[i], mid(pts[i], pts[(i + 1) % n]))
        return path

    def _lens_paint(self, p: QPainter):
        t, lv, ph = self.t, self.lv, self.phase
        p.setPen(Qt.NoPen)
        p.setBrush(BG)
        p.drawEllipse(QPointF(0, 0), D, D)
        p.save()
        p.setClipPath(self._lens)

        # aura: drifting blobs per visible palette, blended additively
        p.setCompositionMode(QPainter.CompositionMode_Plus)
        breathe = 1 + 0.05 * math.sin(t * 1.4)
        for state, w in self.weights.items():
            if w < 0.01:
                continue
            for (fx, fy, off, vw), pix in zip(ORBITS, self._blobs[state]):
                x = math.sin(ph * fx + off) * 34 * self.reach
                y = math.cos(ph * fy + off * 1.3) * 30 * self.reach
                s = (0.95 + lv * 0.5 * vw) * breathe
                p.setOpacity(min(1.0, w * self.bright * (0.75 + 0.35 * lv)))
                p.save()
                p.translate(x, y)
                p.scale(s, s)
                p.drawPixmap(-BLOB, -BLOB, pix)
                p.restore()
        p.setOpacity(1.0)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.drawPixmap(-D, -D, self._vignette)  # depth: darker towards the rim

        # voice line: a calm contour that comes alive while listening / speaking
        if self.line > 0.02:
            amp = 1.2 + lv * 20
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(255, 255, 255, int(255 * self.line * 0.3)), 1.0))
            p.drawPath(self._voice_path(D * 0.52, amp * 0.7, t * 1.1 + 2.0))
            p.setPen(QPen(QColor(255, 255, 255, int(255 * self.line * (0.6 + 0.4 * lv))), 1.6))
            p.drawPath(self._voice_path(D * 0.52, amp, t * 1.3))

        # thinking: one bright comet circling just inside the rim
        if self.think > 0.02:
            grad = QConicalGradient(0, 0, -self.spin)
            grad.setColorAt(0.0, QColor(255, 255, 255, int(220 * self.think)))
            grad.setColorAt(0.28, QColor(255, 255, 255, 0))
            grad.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QBrush(grad), 1.8, Qt.SolidLine, Qt.FlatCap))
            p.drawEllipse(QPointF(0, 0), D - 9, D - 9)

        # confirming: an amber ring breathing slowly
        if self.confirm > 0.02:
            pulse = 0.5 + 0.5 * math.sin(t * 3.2)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(255, 190, 90, int(255 * self.confirm * (0.3 + 0.5 * pulse))), 1.6))
            p.drawEllipse(QPointF(0, 0), D - 10, D - 10)

        # glass: soft top highlight
        p.save()
        p.translate(0, -D * 0.58)
        p.scale(0.85, 0.42)
        p.drawPixmap(-D, -D, self._spec)
        p.restore()
        p.restore()  # clip

        p.setBrush(Qt.NoBrush)
        p.setPen(self._rim)
        p.drawEllipse(QPointF(0, 0), D - 0.6, D - 0.6)

    def _close_button(self, p: QPainter):
        r = D * self.g
        c = QPointF(r * 0.70, -r * 0.70)
        p.setBrush(QColor(14, 16, 22, 240))
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.drawEllipse(c, 9, 9)
        p.setPen(QPen(QColor(235, 238, 245), 1.5, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(c + QPointF(-3, -3), c + QPointF(3, 3))
        p.drawLine(c + QPointF(-3, 3), c + QPointF(3, -3))

    def _pill(self, p: QPainter):
        label, text = self.pill
        p.setOpacity(self.pill_a)
        p.translate(0, (1 - self.pill_a) * 8)  # rises in as it fades in
        p.setBrush(QColor(13, 15, 21, 245))
        p.setPen(QPen(QColor(255, 255, 255, 16), 1))
        p.drawRoundedRect(PILL, 17, 17)
        p.setPen(Qt.NoPen)
        p.setBrush(self._accent(1.0))
        p.drawEllipse(QPointF(PILL.left() + 18, PILL.top() + 15), 3, 3)
        p.setFont(self._f_label)
        p.setPen(self._accent(0.9))
        p.drawText(QRectF(PILL.left() + 28, PILL.top() + 8, PILL.width() - 44, 14),
                   Qt.AlignLeft | Qt.AlignVCenter, label or self.state.upper())
        n = int(self._typed)
        body = text[:n] + ("▍" if n < len(text) else "")  # cursor while revealing
        p.setFont(self._f_text)
        p.setPen(QColor(236, 239, 245))
        p.drawText(QRectF(PILL.left() + 16, PILL.top() + 22, PILL.width() - 32, 20),
                   Qt.AlignLeft | Qt.AlignVCenter,
                   self._fm_text.elidedText(body, Qt.ElideLeft, int(PILL.width() - 32)))
        p.setOpacity(1.0)

    # ---- mouse: drag to move, hover x to close, right-click menu --------------------------
    def _over_close(self, pos) -> bool:
        r = D * self.g
        dx, dy = pos.x() - (CX + r * 0.70), pos.y() - (CY - r * 0.70)
        return dx * dx + dy * dy <= 100

    def enterEvent(self, _):
        self.hover = True

    def leaveEvent(self, _):
        self.hover = False

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._moved = False

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            target = e.globalPosition().toPoint() - self._drag
            if (target - self.frameGeometry().topLeft()).manhattanLength() > 3:
                self._moved = True
                self.anchor = None  # dragging takes over from voice placement
            self.move(target)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            if self._moved:
                self._save_pos()
            elif not self.full and self._over_close(e.position()):
                self.bridge.quit_requested.emit()
            self._drag = None

    def contextMenuEvent(self, e):
        menu = QMenu(self)
        title = QAction("whisperhoe", menu)
        title.setEnabled(False)
        menu.addAction(title)
        menu.addSeparator()
        menu.addAction("Exit fullscreen" if self.full else "Fullscreen",
                       lambda: self.bridge.view("fullscreen", not self.full))
        menu.addAction("Quit", self.bridge.quit_requested.emit)
        menu.exec(e.globalPos())
