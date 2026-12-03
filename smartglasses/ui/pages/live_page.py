"""界面一：实时监控（左原始 / 右识别 + 局域网开关 + 控制按钮）。"""

from __future__ import annotations

from typing import Optional

from PyQt5.QtCore import QTimer, pyqtSignal
from PyQt5.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget)

from ...app.config import Settings
from ...core.hub import FrameHub
from ...domain.entities import SessionState
from ..widgets.dual_view import DualView
from ..widgets.lan_toggle import LanToggle
from ..widgets.stats_bar import StatsBar


class LivePage(QWidget):
    start_requested = pyqtSignal()
    stop_requested = pyqtSignal()
    pause_requested = pyqtSignal(bool)   # True=暂停，False=继续
    lan_toggled = pyqtSignal(bool)

    def __init__(self, hub: FrameHub, settings: Settings, parent: QWidget = None) -> None:
        super().__init__(parent)
        self._hub = hub
        self._settings = settings
        self._state = SessionState.IDLE
        self._last_raw_seq = -1
        self._last_ann_seq = -1
        self._sync = settings.sync_views

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        self.stats = StatsBar()
        layout.addWidget(self.stats)

        self.views = DualView()
        layout.addWidget(self.views, 1)

        self.lan = LanToggle()
        self.lan.toggled.connect(self.lan_toggled.emit)
        layout.addWidget(self.lan)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.start_btn = QPushButton("开始检测")
        self.start_btn.setProperty("role", "primary")
        self.pause_btn = QPushButton("暂停")
        self.stop_btn = QPushButton("停止")
        self.stop_btn.setProperty("role", "danger")
        self.start_btn.clicked.connect(self.start_requested.emit)
        self.stop_btn.clicked.connect(self.stop_requested.emit)
        self.pause_btn.clicked.connect(self._on_pause)
        controls.addWidget(self.start_btn)
        controls.addWidget(self.pause_btn)
        controls.addWidget(self.stop_btn)
        controls.addStretch(1)
        self.hint = QLabel("")
        self.hint.setObjectName("Muted")
        controls.addWidget(self.hint)
        layout.addLayout(controls)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(max(16, int(1000 / max(1, settings.ui_fps))))
        self.set_state(SessionState.IDLE)

    # ------------------------------------------------------------------ 外部接口
    def set_state(self, state: SessionState) -> None:
        self._state = state
        self.stats.set_state(state.value, state.label)
        rules = {
            SessionState.READY: (True, False, False),
            SessionState.RUNNING: (False, True, True),
            SessionState.PAUSED: (False, True, True),
            SessionState.ERROR: (True, False, False),
            SessionState.WARMING: (False, False, False),
            SessionState.SCANNING: (False, False, False),
            SessionState.CONNECTING: (False, False, False),
            SessionState.IDLE: (False, False, False),
        }
        start, pause, stop = rules.get(state, (False, False, False))
        self.start_btn.setEnabled(start)
        self.pause_btn.setEnabled(pause)
        self.stop_btn.setEnabled(stop)
        self.pause_btn.setText("继续" if state == SessionState.PAUSED else "暂停")

    def set_stats(self, stats: dict) -> None:
        self.stats.set_stats(stats)
        library = int(stats.get("library", 0))
        source = stats.get("source") or ""
        self.hint.setText(f"源：{source}" if source else "源：未连接")
        if library == 0 and self._state in (SessionState.READY, SessionState.RUNNING):
            self.hint.setText(self.hint.text() + "   ·   人脸库为空，请到「人脸库」页录入")

    def set_ui_fps(self, fps: int) -> None:
        self._timer.start(max(16, int(1000 / max(1, fps))))

    def set_sync(self, enabled: bool) -> None:
        self._sync = bool(enabled)

    def set_lan_state(self, state: str, url: str = "", error: str = "") -> None:
        self.lan.set_state(state, url, error)

    def clear_views(self) -> None:
        self.views.clear()
        self._last_raw_seq = self._last_ann_seq = -1

    # ------------------------------------------------------------------ 内部
    def _on_pause(self) -> None:
        self.pause_requested.emit(self._state != SessionState.PAUSED)

    def _tick(self) -> None:
        raw = self._hub.raw()
        annotated = self._hub.annotated()

        if self._sync and annotated is not None:
            if annotated.seq != self._last_ann_seq:
                source = self._hub.analyzed_source() or raw
                if source is not None:
                    self.views.raw.set_frame(source.image)
                self.views.annotated.set_frame(annotated.image)
                self._last_ann_seq = annotated.seq
            return

        if raw is not None and raw.seq != self._last_raw_seq:
            self.views.raw.set_frame(raw.image)
            self._last_raw_seq = raw.seq
        if annotated is not None and annotated.seq != self._last_ann_seq:
            self.views.annotated.set_frame(annotated.image)
            self._last_ann_seq = annotated.seq
