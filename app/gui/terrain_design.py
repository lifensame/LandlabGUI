"""Vector identity and the empty terrain view. No image files or network access."""
from __future__ import annotations

from math import cos, sin, tau

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QIcon, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap)
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from ..core.i18n import tr
from .style import ACCENT_LIGHT, ACCENT_AMBER, TEXT


def terrain_icon(name: str) -> QIcon:
    """Draw line symbols on an oversampled 24-unit grid for high-DPI toolbars."""
    pixmap = QPixmap(72, 72)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(3, 3)
    p.setPen(QPen(QColor(ACCENT_LIGHT), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))

    def line(*points):
        path = QPainterPath(QPointF(*points[0]))
        for pt in points[1:]:
            path.lineTo(*pt)
        p.drawPath(path)

    if name == "ridge":
        p.setBrush(QColor("#214C51"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(0, 0, 24, 24), 6, 6)
        p.setBrush(QColor(ACCENT_AMBER))
        p.drawEllipse(QPointF(17, 6.5), 2, 2)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(ACCENT_LIGHT), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        line((3, 15), (9, 6), (14, 13), (16, 10.5), (21, 16))
        p.setPen(QPen(QColor(TEXT), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        line((4, 19), (9, 15), (12, 17), (16, 15), (20, 19))
    elif name == "grid":
        p.drawRoundedRect(QRectF(3, 3, 18, 18), 2, 2)
        for n in (9, 15):
            line((3, n), (21, n))
            line((n, 3), (n, 21))
    elif name == "globe":
        p.drawEllipse(QPointF(12, 12), 9, 9)
        p.drawEllipse(QPointF(12, 12), 4, 9)
        line((3, 12), (21, 12))
    elif name == "presets":
        line((2, 7), (12, 2), (22, 7), (12, 12), (2, 7))
        for n in (12, 17):
            line((2, n), (12, n + 5), (22, n))
    elif name == "history":
        p.drawArc(QRectF(3, 3, 18, 18), 195 * 16, 310 * 16)
        line((3, 3), (3, 9), (9, 9))
        line((12, 7), (12, 12), (15, 14))
    elif name == "focus":
        for _ in range(4):
            line((3, 9), (3, 3), (9, 3))
            p.translate(24, 0)
            p.rotate(90)
    elif name == "lab":
        line((8, 3), (16, 3))
        line((10, 3), (10, 9), (4, 19), (5, 21), (19, 21), (20, 19), (14, 9), (14, 3))
        line((7, 14), (17, 14))
    elif name == "terminal":
        p.drawRoundedRect(QRectF(2, 4, 20, 16), 2, 2)
        line((6, 9), (9, 12), (6, 15))
        line((12, 15), (17, 15))
    p.end()
    return QIcon(pixmap)


class TerrainStart(QWidget):
    """Decorative contour map and real starting actions before the first plot."""

    def __init__(self, presets, new_grid, canvas):
        super().__init__()
        self.setObjectName("terrainStart")
        self.setAccessibleName(tr("地形起点"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 22)
        layout.setSpacing(9)
        self.skip = QPushButton(tr("显示画布"))
        self.skip.setObjectName("showCanvas")
        self.skip.clicked.connect(canvas)
        layout.addWidget(self.skip, alignment=Qt.AlignRight)
        layout.addStretch(1)
        self.headline = QLabel(tr("从一片地形开始"))
        self.headline.setObjectName("startTitle")
        self.headline.setWordWrap(True)
        layout.addWidget(self.headline)
        self.description = QLabel(tr("选择场景预设并按 F5 运行，或用自己的高程数据创建网格。"))
        self.description.setObjectName("startText")
        self.description.setWordWrap(True)
        layout.addWidget(self.description)
        self.presets = QPushButton(tr("选择预设"))
        self.presets.setObjectName("choosePreset")
        self.presets.clicked.connect(presets)
        self.create = QPushButton(tr("新建网格"))
        self.create.clicked.connect(new_grid)
        buttons = QHBoxLayout()
        buttons.addWidget(self.presets)
        buttons.addWidget(self.create)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self._contours = self._build_contours()

    @staticmethod
    def _build_contours():
        # Cache normalized paths once; the background is decorative, not measured data.
        paths = []
        for level in range(1, 29):
            path = QPainterPath()
            for n in range(121):
                t = n * tau / 120
                r = (level + 0.6) * (1 + .14 * sin(3*t) + .06 * cos(5*t) + .04 * sin(8*t))
                point = QPointF(15*r*cos(t) + 1.8*level, 10*r*sin(t) - 1.1*level)
                if n:
                    path.lineTo(point)
                else:
                    path.moveTo(point)
            paths.append(path)
        return paths

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.description.setVisible(self.height() > 265 and self.width() > 295)
        self.headline.setVisible(self.height() > 170 and self.width() > 250)
        self.create.setVisible(self.width() > 295)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        gradient = QLinearGradient(0, h, w, 0)
        gradient.setColorAt(0, QColor("#0C2027"))
        gradient.setColorAt(1, QColor("#16414A"))
        p.fillRect(self.rect(), gradient)
        p.save()
        p.translate(w*.56, h*.32)
        p.rotate(-23)
        scale = min(w/530, h/490)
        p.scale(scale, scale)
        for n, path in enumerate(self._contours):
            color = QColor(ACCENT_LIGHT)
            color.setAlpha(142 if n % 5 == 0 else 61)
            p.setPen(QPen(color, 1.35 if n % 5 == 0 else 1.0))
            p.drawPath(path)
        p.setPen(QPen(QColor(ACCENT_AMBER), 1.6))
        p.drawEllipse(QPointF(0, 0), 6, 6)
        p.setBrush(QColor(ACCENT_AMBER))
        p.drawEllipse(QPointF(0, 0), 1.4, 1.4)
        p.restore()
        fade = QLinearGradient(0, h*.35, 0, h)
        fade.setColorAt(0, QColor(12, 32, 39, 0))
        fade.setColorAt(.62, QColor(12, 32, 39, 228))
        fade.setColorAt(1, QColor(12, 32, 39))
        p.fillRect(self.rect(), fade)
        p.end()
