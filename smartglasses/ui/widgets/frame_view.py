"""单画面控件：QPainter 直接画 QImage（不用 QLabel.setPixmap，避免每帧重建缩放）。"""

from __future__ import annotations

import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QImage, QPainter, QPixmap
from PyQt5.QtWidgets import QSizePolicy, QWidget

from ..theme import COLORS


class FrameView(QWidget):
    def __init__(self, title: str = "", placeholder: str = "等待画面…",
                 parent: QWidget = None) -> None:
        super().__init__(parent)
        self._title = title
        self._placeholder = placeholder
        self._image: QImage = None
        self._buffer = None  # 必须持有 numpy 引用，否则 QImage 会指向已释放内存
        self.setMinimumSize(320, 240)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    # ------------------------------------------------------------------ 数据
    def set_frame(self, frame: np.ndarray) -> None:
        if frame is None or frame.size == 0:
            self.clear()
            return
        if frame.ndim == 2:
            frame = np.repeat(frame[:, :, None], 3, axis=2)
        frame = np.ascontiguousarray(frame)
        height, width = frame.shape[:2]
        stride = int(frame.strides[0])
        try:
            image = QImage(frame.data, width, height, stride, QImage.Format_BGR888)
        except TypeError:  # 某些 PyQt 版本不接受 memoryview
            image = QImage(frame.tobytes(), width, height, stride, QImage.Format_BGR888)
        if image.isNull():  # 极少数平台不支持 BGR888，退回 RGB888
            rgb = np.ascontiguousarray(frame[:, :, ::-1])
            image = QImage(rgb.tobytes(), width, height, int(rgb.strides[0]),
                           QImage.Format_RGB888)
            frame = rgb
        self._buffer = frame
        self._image = image
        self.update()

    def clear(self) -> None:
        self._image = None
        self._buffer = None
        self.update()

    def has_frame(self) -> bool:
        return self._image is not None

    # ------------------------------------------------------------------ 绘制
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect().adjusted(0, 0, -1, -1)
        painter.fillRect(rect, Qt.black)

        if self._image is None:
            painter.setPen(QColor(COLORS["muted"]))
            painter.drawText(rect, Qt.AlignCenter, self._placeholder)
        else:
            source = self._image
            target = rect
            ratio = min(target.width() / source.width(), target.height() / source.height())
            width = int(source.width() * ratio)
            height = int(source.height() * ratio)
            target = target.adjusted((target.width() - width) // 2, (target.height() - height) // 2,
                                     -(target.width() - width) // 2, -(target.height() - height) // 2)
            painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
            painter.drawImage(target, source)

        painter.setPen(QColor(COLORS["border"]))
        painter.drawRect(rect)
        if self._title:
            painter.fillRect(rect.left(), rect.top(), self._text_width(painter, self._title) + 18, 24,
                             Qt.black)
            painter.setPen(QColor(COLORS["muted"]))
            painter.drawText(rect.left() + 10, rect.top() + 17, self._title)
        painter.end()

    @staticmethod
    def _text_width(painter: QPainter, text: str) -> int:
        return painter.fontMetrics().horizontalAdvance(text)

    # ------------------------------------------------------------------ 其它
    def to_pixmap(self) -> QPixmap:
        if self._image is None:
            return QPixmap()
        return QPixmap.fromImage(self._image)
