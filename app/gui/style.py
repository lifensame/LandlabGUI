"""Terrain workbench: dark slate, topographic mint and warm survey markers."""
from __future__ import annotations

import matplotlib
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QProxyStyle, QStyle

BG_ROOT      = "#0B191E"
BG_PANEL     = "#12252B"
BG_CARD      = "#162E36"
BG_LIGHT     = "#1B363D"
BG_HOVER     = "#24474D"
BG_INPUT     = "#0D1D23"
BORDER       = "#28444D"
BORDER_LIGHT = "#395C64"
BORDER_FOCUS = "#82EACB"
TEXT         = "#ECF7F4"
TEXT_MUTED   = "#A6BEC1"
TEXT_DIM     = "#77959A"
ACCENT       = "#176754"
ACCENT_LIGHT = "#69E2BF"
ACCENT_GREEN = "#3ED2A6"
ACCENT_RED   = "#FF9C95"
ACCENT_AMBER = "#F7B866"
SEL          = "#205249"

DARK_QSS = f"""
QWidget {{
    color: {TEXT};
    font-family: "Microsoft YaHei UI", "Segoe UI", "Noto Sans CJK SC", sans-serif;
    font-size: 12px;
}}
QMainWindow, QDialog, QScrollArea, QStatusBar, QTabWidget {{
    background: {BG_ROOT};
}}
QMainWindow::separator, QSplitter::handle {{
    background: {BG_ROOT};
    height: 5px;
    width: 5px;
}}
QMainWindow::separator:hover, QSplitter::handle:hover {{
    background: {BORDER_LIGHT};
}}
QLabel, QCheckBox, QRadioButton {{ background: transparent; }}
QMenuBar {{
    background: {BG_ROOT};
    color: {TEXT_MUTED};
    padding: 1px 5px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 4px 10px;
    border-radius: 4px;
}}
QMenu, QComboBox QAbstractItemView, QToolTip {{
    background: {BG_CARD};
    border: 1px solid {BORDER_LIGHT};
    padding: 4px;
    color: {TEXT};
}}
QMenu::item {{
    padding: 6px 24px;
    border-radius: 3px;
}}
QMenu::item:selected, QMenuBar::item:selected {{
    background: {SEL};
    color: {TEXT};
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER};
    margin: 4px;
}}
QToolBar {{
    background: {BG_PANEL};
    spacing: 4px;
    padding: 3px 6px;
}}
QToolBar#terrainToolbar {{
    background: {BG_CARD};
    border-top: 1px solid {BORDER};
    border-bottom: 1px solid {BORDER_LIGHT};
    padding: 5px 10px;
    spacing: 6px;
}}
QToolBar::separator {{
    width: 1px;
    background: {BORDER_LIGHT};
    margin: 4px 6px;
}}
QLabel#workbenchName {{
    font: bold 17px "Segoe UI", "Noto Sans", sans-serif;
    color: {TEXT};
    padding-right: 5px;
}}
QToolButton, QPushButton {{
    color: {TEXT};
    border: 1px solid {BORDER_LIGHT};
    border-radius: 5px;
    padding: 5px 10px;
    background: {BG_LIGHT};
}}
QToolButton {{
    background: transparent;
    border-color: transparent;
    padding: 4px 7px;
}}
QToolButton:hover, QPushButton:hover {{
    background: {BG_HOVER};
    border-color: {BORDER_LIGHT};
    color: white;
}}
QToolButton:pressed, QToolButton:checked, QPushButton:checked, QPushButton:pressed {{
    background: {SEL};
    border-color: {ACCENT};
    color: {ACCENT_LIGHT};
}}
QPushButton#editStep {{ color: {ACCENT_LIGHT}; }}
QPushButton#deleteStep {{ color: {ACCENT_RED}; }}
QPushButton#stopWorkflow:enabled {{
    background: #582C32;
    border-color: #BA625C;
    color: #FFDEDD;
    font-weight: bold;
}}
QPushButton#stopWorkflow:hover:enabled {{ background: #833E43; }}
QPushButton#runWorkflow:enabled, QPushButton#choosePreset {{
    background: {ACCENT_LIGHT};
    border-color: {ACCENT_LIGHT};
    color: #082F2A;
    font-weight: bold;
}}
QPushButton#runWorkflow:hover:enabled, QPushButton#choosePreset:hover {{
    background: #9DF3D7;
}}
QPushButton#runWorkflow:pressed:enabled, QPushButton#choosePreset:pressed {{
    background: #43BF9F;
}}
QPushButton:disabled, QToolButton:disabled, QCheckBox:disabled, QMenu::item:disabled {{
    color: {TEXT_DIM};
}}
QPushButton:disabled {{
    background: {BG_ROOT};
    border-color: {BORDER};
}}
QLabel#duration {{
    font-size: 18px;
    font-weight: bold;
    color: {ACCENT_AMBER};
}}
QLabel#startTitle {{
    font-weight: bold;
    font-size: 22px;
    color: {TEXT};
}}
QLabel#startText {{ font-size: 13px; color: #C9DEDC; }}
QPushButton#showCanvas {{ background: {BG_PANEL}; color: {TEXT}; }}
QPushButton#showCanvas:hover {{ background: {BG_HOVER}; }}
QLabel#workflowTip {{ color: {TEXT_MUTED}; font-size: 11px; }}
QLabel#gridDescription {{
    color: {ACCENT_LIGHT};
    background: {BG_INPUT};
    border-left: 2px solid {ACCENT};
    padding: 6px;
}}
QLineEdit, QPlainTextEdit, QTextEdit {{
    background: {BG_INPUT};
    color: {TEXT};
    border: 1px solid {BORDER_LIGHT};
    border-radius: 4px;
    padding: 4px 6px;
    selection-background-color: {ACCENT};
    selection-color: white;
}}
QSpinBox, QDoubleSpinBox, QComboBox {{ min-height: 26px; }}
QComboBox:hover {{ border-color: {ACCENT_LIGHT}; }}
QTreeWidget, QListWidget, QListView, QTableWidget {{
    background: {BG_INPUT};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 4px;
    padding: 2px;
    selection-background-color: {SEL};
    selection-color: white;
}}
QTreeWidget::item, QListWidget::item {{
    padding: 4px;
    border-radius: 3px;
}}
QTreeWidget::item:hover, QListWidget::item:hover {{
    background: {BG_HOVER};
}}
QTreeWidget::item:selected, QListWidget::item:selected {{
    background: {SEL};
    color: white;
}}
QTreeWidget::item:has-children {{
    color: {ACCENT_LIGHT};
}}
QHeaderView::section {{
    background: {BG_CARD};
    color: {TEXT_MUTED};
    border: none;
    border-right: 1px solid {BORDER};
    border-bottom: 1px solid {BORDER};
    padding: 6px;
}}
QGroupBox {{
    background: {BG_PANEL};
    border: 1px solid {BORDER};
    border-radius: 6px;
    margin-top: 10px;
    padding: 12px 5px 4px 5px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0px 6px;
    background: {BG_PANEL};
    color: {ACCENT_LIGHT};
    font-weight: bold;
}}
QTabWidget::pane {{
    border: 1px solid {BORDER};
    background: {BG_PANEL};
}}
QTabBar::tab {{
    background: {BG_ROOT};
    color: {TEXT_MUTED};
    padding: 7px 10px;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:hover {{
    color: white;
    background: {BG_LIGHT};
}}
QTabBar::tab:selected {{
    background: {BG_PANEL};
    color: {ACCENT_LIGHT};
    border-bottom: 2px solid {ACCENT_LIGHT};
    font-weight: bold;
}}
QDockWidget {{ color: {TEXT}; }}
QDockWidget::title {{
    background: {BG_PANEL};
    color: {TEXT_MUTED};
    padding: 5px 10px;
    border-bottom: 1px solid {BORDER};
    font-weight: bold;
}}
QStatusBar {{
    border-top: 1px solid {BORDER};
    padding: 2px 6px;
}}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {TEXT_MUTED}; }}
QStatusBar QLabel[metric="true"] {{
    background: {BG_PANEL};
    color: {ACCENT_LIGHT};
    border-radius: 3px;
    padding: 2px 8px;
    font-size: 11px;
}}
QProgressBar {{
    background: {BG_INPUT};
    border: 1px solid {BORDER};
    border-radius: 4px;
    color: white;
    text-align: center;
    font-size: 11px;
}}
QProgressBar::chunk {{
    background: {ACCENT};
    border-radius: 3px;
}}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0px; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
    background: {BORDER_LIGHT};
    border-radius: 4px;
    min-height: 24px;
    min-width: 24px;
}}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{
    background: {ACCENT_LIGHT};
}}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0px; height: 0px; }}
QCheckBox, QRadioButton {{ spacing: 6px; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QTreeWidget:focus, QListWidget:focus,
QPushButton:focus, QToolButton:focus {{
    border: 1px solid {BORDER_FOCUS};
}}
QPushButton#runWorkflow:focus, QPushButton#choosePreset:focus {{
    border: 1px solid {ACCENT_AMBER};
}}
"""


class _TerrainStyle(QProxyStyle):
    """Keep selection shape visible without relying on color or external tick assets."""

    def drawPrimitive(self, element, option, painter, widget=None):
        if element not in (QStyle.PE_IndicatorCheckBox, QStyle.PE_IndicatorRadioButton):
            return super().drawPrimitive(element, option, painter, widget)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(option.rect).adjusted(1, 1, -1, -1)
        checked = bool(option.state & QStyle.State_On)
        active = bool(option.state & (QStyle.State_HasFocus | QStyle.State_MouseOver))
        stroke = ACCENT_LIGHT if active or checked else TEXT_MUTED
        if not option.state & QStyle.State_Enabled:
            painter.setOpacity(.5)
        painter.setPen(QPen(QColor(stroke), 1.25))
        painter.setBrush(QColor(BG_INPUT))
        if element == QStyle.PE_IndicatorRadioButton:
            painter.drawEllipse(rect)
            if checked:
                painter.setBrush(QColor(stroke))
                painter.drawEllipse(rect.adjusted(3, 3, -3, -3))
        else:
            painter.drawRoundedRect(rect, 2.5, 2.5)
            painter.setPen(QPen(QColor(stroke), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.translate(rect.topLeft())
            painter.scale(rect.width()/12, rect.height()/12)
            if checked:
                painter.drawLine(QPointF(2.5, 6), QPointF(5, 8.5))
                painter.drawLine(QPointF(5, 8.5), QPointF(9.5, 3.5))
            elif option.state & QStyle.State_NoChange:
                painter.drawLine(QPointF(3, 6), QPointF(9, 6))
        painter.restore()


def apply(app):
    """Apply a matching palette to native controls (arrows, check marks, icons)."""
    app.setStyle(_TerrainStyle("Fusion"))
    palette = app.palette()
    for role, value in (
        (QPalette.Window, BG_ROOT), (QPalette.WindowText, TEXT),
        (QPalette.Base, BG_INPUT), (QPalette.AlternateBase, BG_PANEL),
        (QPalette.Button, BG_LIGHT), (QPalette.ButtonText, TEXT),
        (QPalette.Text, TEXT), (QPalette.PlaceholderText, TEXT_MUTED),
        (QPalette.Highlight, ACCENT), (QPalette.HighlightedText, TEXT),
        (QPalette.ToolTipBase, BG_CARD), (QPalette.ToolTipText, TEXT),
    ):
        palette.setColor(role, QColor(value))
    app.setPalette(palette)
    app.setStyleSheet(DARK_QSS)
    matplotlib.rcParams.update({
        "figure.facecolor": BG_PANEL,
        "axes.facecolor": BG_INPUT,
        "savefig.facecolor": BG_PANEL,
        "axes.edgecolor": BORDER,
        "axes.labelcolor": TEXT_MUTED,
        "xtick.color": TEXT_MUTED,
        "ytick.color": TEXT_MUTED,
        "text.color": TEXT,
        "grid.color": BORDER,
        "font.sans-serif": ["Microsoft YaHei UI", "Segoe UI", "SimHei",
                            "Noto Sans CJK SC", "Noto Sans CJK JP", "DejaVu Sans"],
        "axes.unicode_minus": False,
    })
