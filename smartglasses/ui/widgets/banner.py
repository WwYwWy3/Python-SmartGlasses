"""顶部横幅：错误常驻、提示自动消失。"""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from ..theme import COLORS, rgba

_LEVEL_COLOR = {"info": COLORS["accent"], "warning": COLORS["amber"],
                "error": COLORS["red"], "success": COLORS["green"]}


class Banner(QFrame):
    action_clicked = pyqtSignal()

    def __init__(self, parent: QWidget = None) -> None:
        super().__init__(parent)
        self.setVisible(False)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 6, 8, 6)
        layout.setSpacing(10)

        self._text = QLabel("")
        self._text.setWordWrap(True)
        layout.addWidget(self._text, 1)

        self._action = QPushButton("重试")
        self._action.setVisible(False)
        self._action.clicked.connect(self.action_clicked.emit)
        layout.addWidget(self._action)

        self._close = QPushButton("×")
        self._close.setFixedWidth(28)
        self._close.clicked.connect(self.hide)
        layout.addWidget(self._close)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(self, level: str, text: str, auto_hide_ms: int = 0,
                     action: Optional[str] = None) -> None:
        color = _LEVEL_COLOR.get(level, COLORS["accent"])
        self.setStyleSheet(
            f"QFrame {{ background: {rgba(color, 0.12)};"
            f" border: 1px solid {rgba(color, 0.45)}; border-radius: 8px; }}"
            f"QLabel {{ color: {color}; background: transparent; }}"
        )
        self._text.setText(text)
        self._action.setVisible(bool(action))
        if action:
            self._action.setText(action)
        self.setVisible(True)
        self._timer.stop()
        if auto_hide_ms:
            self._timer.start(auto_hide_ms)
