"""左右双窗：左=原始画面，右=识别画面。"""

from __future__ import annotations

import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QSplitter, QVBoxLayout, QWidget

from .frame_view import FrameView


class DualView(QWidget):
    def __init__(self, parent: QWidget = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.raw = FrameView(title="原始画面", placeholder="点击「开始检测」后显示摄像头画面")
        self.annotated = FrameView(title="识别画面", placeholder="识别结果会显示在这里")

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self.raw)
        splitter.addWidget(self.annotated)
        splitter.setSizes([1, 1])
        splitter.setChildrenCollapsible(False)
        layout.addWidget(splitter)

    def clear(self) -> None:
        self.raw.clear()
        self.annotated.clear()
