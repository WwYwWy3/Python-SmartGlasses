"""顶部状态条：状态芯片 + 关键指标。"""

from __future__ import annotations

from typing import Dict

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

_CHIP_LEVEL = {"running": "ok", "paused": "busy", "scanning": "busy",
               "connecting": "busy", "warming": "busy", "ready": "idle",
               "idle": "idle", "error": "error"}


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class StatsBar(QFrame):
    def __init__(self, parent: QWidget = None) -> None:
        super().__init__(parent)
        self.setObjectName("Panel")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(18)

        self._chip = QLabel("空闲")
        self._chip.setObjectName("Chip")
        self._chip.setProperty("level", "idle")
        layout.addWidget(self._chip)

        self._fps = self._metric(layout, "识别")
        self._infer = self._metric(layout, "耗时")
        self._faces = self._metric(layout, "画面")
        self._library = self._metric(layout, "底库")

        layout.addStretch(1)
        self._source = QLabel("未连接")
        self._source.setObjectName("Muted")
        layout.addWidget(self._source)

    @staticmethod
    def _metric(layout: QHBoxLayout, caption: str) -> QLabel:
        box = QWidget()
        box.setObjectName("Metric")
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        label = QLabel(caption)
        label.setObjectName("Muted")
        value = QLabel("-")
        value.setMinimumWidth(52)
        row.addWidget(label)
        row.addWidget(value)
        layout.addWidget(box)
        return value

    def set_state(self, value: str, text: str) -> None:
        self._chip.setText(text)
        self._chip.setProperty("level", _CHIP_LEVEL.get(value, "idle"))
        _repolish(self._chip)

    def set_stats(self, stats: Dict) -> None:
        self._fps.setText(f"{float(stats.get('analysis_fps', 0)):.1f} fps")
        self._infer.setText(f"{float(stats.get('inference_ms', 0)):.0f} ms")
        self._faces.setText(str(int(stats.get("faces", 0))))
        self._library.setText(f"{int(stats.get('library', 0))} 人")
        source = stats.get("source") or ""
        self._source.setText(source if source else "未连接")

    def clear_source(self) -> None:
        self._source.setText("未连接")
