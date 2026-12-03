"""局域网开关 + 地址展示（合并进第一个界面）。"""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QGuiApplication
from PyQt5.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QMessageBox,
                             QPushButton, QWidget)

from ..theme import COLORS


class LanToggle(QFrame):
    toggled = pyqtSignal(bool)

    def __init__(self, parent: QWidget = None) -> None:
        super().__init__(parent)
        self.setObjectName("Panel")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(12)

        self._switch = QCheckBox("局域网开放")
        self._switch.toggled.connect(self._on_toggled)
        layout.addWidget(self._switch)

        self._dot = QLabel("●")
        self._dot.setStyleSheet(f"color: {COLORS['muted']};")
        layout.addWidget(self._dot)

        self._url = QLabel("关闭")
        self._url.setObjectName("Muted")
        self._url.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self._url, 1)

        self._copy = QPushButton("复制地址")
        self._copy.setEnabled(False)
        self._copy.clicked.connect(self._copy_url)
        layout.addWidget(self._copy)

        self._qr = QPushButton("二维码")
        self._qr.setEnabled(False)
        self._qr.clicked.connect(self._show_qr)
        layout.addWidget(self._qr)

        self._url_text = ""

    # ------------------------------------------------------------------ 状态
    def set_state(self, state: str, url: str = "", error: str = "") -> None:
        """state: closed | opening | open | error"""
        self._switch.blockSignals(True)
        try:
            if state == "open":
                self._switch.setChecked(True)
                self._switch.setEnabled(True)
                self._dot.setStyleSheet(f"color: {COLORS['green']};")
                self._url.setText(url)
                self._url.setStyleSheet(f"color: {COLORS['accent']};")
                self._url_text = url
                self._copy.setEnabled(bool(url))
                self._qr.setEnabled(bool(url))
            elif state == "opening":
                self._switch.setChecked(True)
                self._switch.setEnabled(False)
                self._dot.setStyleSheet(f"color: {COLORS['amber']};")
                self._url.setText("正在开放端口…")
                self._url.setStyleSheet(f"color: {COLORS['amber']};")
                self._url_text = ""
                self._copy.setEnabled(False)
                self._qr.setEnabled(False)
            elif state == "error":
                self._switch.setChecked(False)
                self._switch.setEnabled(True)
                self._dot.setStyleSheet(f"color: {COLORS['red']};")
                self._url.setText(error or "打开失败")
                self._url.setStyleSheet(f"color: {COLORS['red']};")
                self._url_text = ""
                self._copy.setEnabled(False)
                self._qr.setEnabled(False)
            else:
                self._switch.setChecked(False)
                self._switch.setEnabled(True)
                self._dot.setStyleSheet(f"color: {COLORS['muted']};")
                self._url.setText("关闭")
                self._url.setStyleSheet(f"color: {COLORS['muted']};")
                self._url_text = ""
                self._copy.setEnabled(False)
                self._qr.setEnabled(False)
        finally:
            self._switch.blockSignals(False)

    def set_busy(self, busy: bool) -> None:
        self._switch.setEnabled(not busy)

    # ------------------------------------------------------------------ 事件
    def _on_toggled(self, checked: bool) -> None:
        self.toggled.emit(bool(checked))

    def _copy_url(self) -> None:
        if self._url_text:
            QGuiApplication.clipboard().setText(self._url_text)

    def _show_qr(self) -> None:
        if not self._url_text:
            return
        try:
            import qrcode  # 可选依赖
        except ImportError:
            QMessageBox.information(self, "二维码", "未安装 qrcode，可执行：pip install qrcode[pil]")
            return
        image = qrcode.make(self._url_text)
        image.save("lan-qr.png")
        QMessageBox.information(self, "二维码", "已保存到 lan-qr.png，用手机扫码即可打开。")
