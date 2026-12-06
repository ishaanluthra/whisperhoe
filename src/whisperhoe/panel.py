"""Activity panel: a card on the right edge listing what the assistant just did and found.

Shows each action, brain step, result and answer as it happens, then slides away when idle
(mode "auto"), stays up ("always"), or never shows ("off"). Never takes focus or blocks clicks.
"""

import time
from collections import deque

from PySide6.QtCore import QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QApplication, QWidget

KIND_STYLE = {  # dot colour, label
    "heard": ((150, 160, 180), "YOU"),
    "do": ((90, 200, 255), "DOING"),
    "step": ((150, 120, 255), "STEP"),
    "result": ((90, 230, 170), "DONE"),
    "answer": ((255, 255, 255), "ANSWER"),
    "info": ((255, 200, 110), "INFO"),
    "error": ((255, 110, 110), "PROBLEM"),
}
PANEL_W = 400
PAD = 16
IDLE_HIDE_S = 10.0


class ActivityPanel(QWidget):
    def __init__(self, bridge, mode: str = "auto"):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool |
                            Qt.BypassWindowManagerHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.mode = mode  # auto | always | off
        self.fullscreen = False
        self.items: deque = deque(maxlen=60)  # (time, kind, text)
        self.until = 0.0
        self.f_label = QFont("JetBrainsMono Nerd Font")
        self.f_label.setPixelSize(9)
        self.f_label.setBold(True)
        self.f_label.setLetterSpacing(QFont.AbsoluteSpacing, 1.4)
        self.f_text = QFont("Sans")
        self.f_text.setPixelSize(13)
        self.fm = QFontMetrics(self.f_text)
        geo = QApplication.primaryScreen().availableGeometry()
        self.max_h = int(geo.height() * 0.7)
        self.move(geo.right() - PANEL_W - 18, geo.top() + 60)
        self.resize(PANEL_W, 120)
        bridge.log_added.connect(self.add)
        bridge.view_changed.connect(self.on_view)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._auto_hide)
        self.timer.start(500)

    def add(self, kind: str, text: str):
        self.items.appendleft((time.time(), kind, " ".join(text.split())))
        self.until = time.monotonic() + IDLE_HIDE_S
        self._refresh()

    def on_view(self, name: str, on: bool):
        if name == "panel":
            self.mode = "always" if on else "off"
        elif name == "fullscreen":
            self.fullscreen = on  # the fullscreen view has its own feed
        self._refresh()

    def _auto_hide(self):
        if self.mode == "auto" and self.isVisible() and time.monotonic() > self.until:
            self.hide()

    def _layout(self) -> list[tuple[str, str, str, int]]:
        """(kind, time label, text, wrapped height) newest first, as many as fit."""
        rows, h = [], PAD + 22
        for t, kind, text in self.items:
            tr = self.fm.boundingRect(QRect(0, 0, PANEL_W - 2 * PAD - 14, 2000), Qt.TextWordWrap, text)
            rh = 16 + min(tr.height(), 7 * self.fm.lineSpacing()) + 10
            if h + rh > self.max_h:
                break
            rows.append((kind, time.strftime("%-I:%M", time.localtime(t)), text, rh))
            h += rh
        return rows

    def _refresh(self):
        show = (self.items and not self.fullscreen and
                (self.mode == "always" or (self.mode == "auto" and time.monotonic() < self.until)))
        if not show:
            self.hide()
            return
        rows = self._layout()
        height = PAD + 22 + sum(r[3] for r in rows) + 6
        self.resize(PANEL_W, height)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, PANEL_W, height), 18, 18)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))
        self._rows = rows
        self.show()
        self.raise_()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(255, 255, 255, 18), 1))
        p.setBrush(QColor(11, 13, 19, 246))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 18, 18)
        p.setFont(self.f_label)
        p.setPen(QColor(140, 150, 175))
        p.drawText(QRect(PAD, PAD - 4, PANEL_W - 2 * PAD, 16), Qt.AlignLeft | Qt.AlignVCenter, "ACTIVITY")
        y = PAD + 22
        for kind, when, text, rh in getattr(self, "_rows", []):
            color, label = KIND_STYLE.get(kind, KIND_STYLE["info"])
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(*color))
            p.drawEllipse(PAD + 3, y + 5, 6, 6)
            p.setFont(self.f_label)
            p.setPen(QColor(*color, 220))
            p.drawText(QRect(PAD + 14, y, 200, 16), Qt.AlignLeft | Qt.AlignVCenter, label)
            p.setPen(QColor(120, 128, 145))
            p.drawText(QRect(PANEL_W - PAD - 60, y, 60, 16), Qt.AlignRight | Qt.AlignVCenter, when)
            p.setFont(self.f_text)
            p.setPen(QColor(232, 236, 244) if kind != "heard" else QColor(170, 178, 195))
            p.drawText(QRect(PAD + 14, y + 16, PANEL_W - 2 * PAD - 14, rh - 22), Qt.TextWordWrap, text)
            y += rh
