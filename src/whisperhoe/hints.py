"""Full-screen click helpers drawn over everything: a numbered 3x3 grid, or numbered labels.

The window is shaped (XShape mask) to just the lines and labels, so it works without a
compositor and never hides or blocks what is underneath.
"""

from PySide6.QtCore import QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QRegion
from PySide6.QtWidgets import QApplication, QWidget

LINE = QColor(140, 160, 255)
LABEL_BG = QColor(12, 14, 20, 245)
LABEL_FG = QColor(240, 243, 250)


class HintLayer(QWidget):
    def __init__(self, bridge):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool |
                            Qt.BypassWindowManagerHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setGeometry(QApplication.primaryScreen().geometry())
        self.grid: QRect | None = None
        self.items: list[tuple[int, int, str]] = []
        self.box: QRect | None = None  # brief outline of what is about to be clicked
        self.font_grid = QFont("Sans")
        self.font_grid.setPixelSize(18)
        self.font_grid.setBold(True)
        self.font_hint = QFont("Sans")
        self.font_hint.setPixelSize(12)
        self.font_hint.setBold(True)
        self.fm_hint = QFontMetrics(self.font_hint)
        bridge.grid_changed.connect(self.show_grid)
        bridge.hints_changed.connect(self.show_hints)
        bridge.flash_changed.connect(self.show_flash)

    # ---- geometry -------------------------------------------------------------------------
    def _cells(self):
        g = self.grid
        for i in range(9):
            r, c = divmod(i, 3)
            yield i + 1, QRect(g.x() + c * g.width() // 3, g.y() + r * g.height() // 3,
                               g.width() // 3, g.height() // 3)

    def _grid_label(self, cell: QRect) -> QRect:
        return QRect(cell.center().x() - 18, cell.center().y() - 15, 36, 30)

    def _hint_label(self, x: int, y: int, text: str) -> QRect:
        w = self.fm_hint.horizontalAdvance(text) + 10
        return QRect(x - w // 2, y - 9, w, 18)

    def _refresh(self):
        if not self.grid and not self.items and not self.box:
            self.hide()
            return
        region = QRegion()
        if self.box:
            outer = self.box.adjusted(-4, -4, 4, 4)
            region = region.united(QRegion(outer).subtracted(QRegion(self.box.adjusted(-1, -1, 1, 1))))
        if self.grid:
            g = self.grid
            for i in range(4):
                x = g.x() + i * g.width() // 3
                y = g.y() + i * g.height() // 3
                region = region.united(QRegion(QRect(x - 1, g.y(), 2, g.height())))
                region = region.united(QRegion(QRect(g.x(), y - 1, g.width(), 2)))
            for _, cell in self._cells():
                region = region.united(QRegion(self._grid_label(cell)))
        for x, y, text in self.items:
            region = region.united(QRegion(self._hint_label(x, y, text)))
        self.setMask(region)
        self.show()
        self.raise_()
        self.update()

    def show_grid(self, x: int, y: int, w: int, h: int):
        self.grid = QRect(x, y, w, h) if w > 0 and h > 0 else None
        self._refresh()

    def show_flash(self, x: int, y: int, w: int, h: int):
        self.box = QRect(x, y, w, h)
        self._refresh()
        QTimer.singleShot(450, self._end_flash)

    def _end_flash(self):
        self.box = None
        self._refresh()

    def show_hints(self, items: list):
        self.items = [(int(x), int(y), str(label)) for x, y, label in items]
        self._refresh()

    # ---- painting -------------------------------------------------------------------------
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.box:
            p.fillRect(self.box.adjusted(-4, -4, 4, 4), QColor(90, 230, 200))
        if self.grid:
            p.fillRect(self.rect(), LINE)  # the mask leaves only the lines visible
            p.setFont(self.font_grid)
            for n, cell in self._cells():
                box = self._grid_label(cell)
                p.setPen(QPen(LINE, 1))
                p.setBrush(LABEL_BG)
                p.drawRoundedRect(QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
                p.setPen(LABEL_FG)
                p.drawText(box, Qt.AlignCenter, str(n))
        p.setFont(self.font_hint)
        for x, y, text in self.items:
            box = self._hint_label(x, y, text)
            p.setPen(QPen(LINE, 1))
            p.setBrush(LABEL_BG)
            p.drawRoundedRect(QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5), 5, 5)
            p.setPen(LABEL_FG)
            p.drawText(box, Qt.AlignCenter, text)
