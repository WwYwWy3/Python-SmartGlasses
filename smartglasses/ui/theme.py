"""统一的暗色主题。所有控件通过 objectName / 属性拿到样式，避免散落的 setStyleSheet。"""

from __future__ import annotations

COLORS = {
    "bg": "#0b0d10",
    "panel": "#141920",
    "panel2": "#1a212b",
    "border": "#232b36",
    "text": "#e8ecf1",
    "muted": "#7c8796",
    "accent": "#3d9bff",
    "green": "#3ddc84",
    "amber": "#f5b544",
    "red": "#ff5c5c",
}


def rgba(color: str, alpha: float) -> str:
    """把 #RRGGBB 转成 Qt 样式表能识别的 rgba()。"""
    value = color.lstrip("#")
    red, green, blue = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    return f"rgba({red},{green},{blue},{alpha:.2f})"

QSS = """
QWidget {
    background-color: %(bg)s;
    color: %(text)s;
    font-family: "Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC", sans-serif;
    font-size: 13px;
}
QMainWindow::separator { background: %(border)s; width: 1px; height: 1px; }

/* 文字类控件默认透明，否则会被 QWidget 的底色切成一块块"输入框" */
QLabel { background-color: transparent; }
QCheckBox { background-color: transparent; }
QRadioButton { background-color: transparent; }
QWidget#Metric { background-color: transparent; }
QWidget#Transparent { background-color: transparent; }

QFrame#Panel {
    background-color: %(panel)s;
    border: 1px solid %(border)s;
    border-radius: 10px;
}

QLabel#Muted { color: %(muted)s; }
QLabel#H1 { font-size: 18px; font-weight: 600; }
QLabel#SectionTitle { font-size: 14px; font-weight: 600; color: %(text)s; }

QLabel#Chip {
    border-radius: 9px;
    padding: 2px 10px;
    font-size: 12px;
}
QLabel#Chip[level="idle"]    { background: #222a35; color: %(muted)s; }
QLabel#Chip[level="busy"]    { background: #2a231a; color: %(amber)s; }
QLabel#Chip[level="ok"]      { background: #16301f; color: %(green)s; }
QLabel#Chip[level="error"]   { background: #33191b; color: %(red)s; }

QPushButton {
    background-color: %(panel2)s;
    border: 1px solid %(border)s;
    border-radius: 8px;
    padding: 7px 16px;
}
QPushButton:hover { border-color: #3a4757; }
QPushButton:pressed { background-color: #10151c; }
QPushButton:disabled { color: #4d5663; border-color: #1b222b; background-color: #11161d; }

QPushButton[role="primary"] {
    background-color: %(accent)s;
    border: 1px solid %(accent)s;
    color: #06121f;
    font-weight: 600;
}
QPushButton[role="primary"]:hover { background-color: #5aabff; }
QPushButton[role="primary"]:disabled { background-color: #1d3147; color: #4d627a; border-color: #1d3147; }

QPushButton[role="danger"] { color: %(red)s; border-color: #43222a; }

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: #0f141a;
    border: 1px solid %(border)s;
    border-radius: 7px;
    padding: 6px 9px;
    selection-background-color: %(accent)s;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border-color: %(accent)s;
}
QComboBox QAbstractItemView {
    background: %(panel2)s;
    border: 1px solid %(border)s;
    selection-background-color: #24303f;
}

QCheckBox { spacing: 8px; }
QCheckBox::indicator {
    width: 16px; height: 16px; border-radius: 4px;
    border: 1px solid #3a4757; background: #0f141a;
}
QCheckBox::indicator:checked { background: %(accent)s; border-color: %(accent)s; }

QListWidget {
    background: transparent;
    border: none;
    outline: none;
}
QListWidget::item {
    padding: 10px 12px;
    border-radius: 8px;
    margin: 2px 0;
}
QListWidget::item:selected { background: #1d2a3a; color: %(text)s; }
QListWidget::item:hover { background: #161e28; }

QListWidget#Nav { background: %(panel)s; border-right: 1px solid %(border)s; }
QListWidget#Nav::item { padding: 12px 14px; margin: 4px 8px; font-size: 14px; }

QGroupBox {
    border: 1px solid %(border)s;
    border-radius: 10px;
    margin-top: 14px;
    padding: 14px 12px 10px 12px;
    background: %(panel)s;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: %(muted)s;
    font-weight: 600;
}

QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #2b3644; border-radius: 5px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #3a4757; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }

QStatusBar { background: %(panel)s; border-top: 1px solid %(border)s; color: %(muted)s; }
QStatusBar QLabel { color: %(muted)s; }

QSplitter::handle { background: %(border)s; width: 2px; }

QToolTip {
    background: %(panel2)s;
    color: %(text)s;
    border: 1px solid %(border)s;
    padding: 4px 6px;
}
""" % COLORS
