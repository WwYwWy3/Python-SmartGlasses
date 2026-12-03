"""主窗口：导航 + 页面栈 + 状态条 + 全局错误横幅。"""

from __future__ import annotations

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                             QMainWindow, QStackedWidget, QVBoxLayout, QWidget)

from ..app.config import Settings, SettingsStore
from ..core.hub import FrameHub
from ..domain.entities import SessionState
from ..features.live_session import LiveSession
from ..platforms.lan_gateway import LanGateway
from .pages.enroll_page import EnrollPage
from .pages.live_page import LivePage
from .pages.settings_page import SettingsPage
from .theme import QSS
from .widgets.banner import Banner


class MainWindow(QMainWindow):
    def __init__(self, store: SettingsStore, settings: Settings, hub: FrameHub,
                 session: LiveSession, gateway: LanGateway) -> None:
        super().__init__()
        self._store = store
        self._settings = settings
        self._hub = hub
        self._session = session
        self._gateway = gateway

        self.setWindowTitle("SmartGlasses · 人脸识别")
        self.resize(1360, 860)
        self.setStyleSheet(QSS)

        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._nav = QListWidget()
        self._nav.setObjectName("Nav")
        self._nav.setFixedWidth(172)
        for text in ("实时监控", "人脸库", "设置"):
            self._nav.addItem(QListWidgetItem(text))
        self._nav.currentRowChanged.connect(self._on_nav)
        root.addWidget(self._nav)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(10, 10, 10, 6)
        right_layout.setSpacing(8)

        self.banner = Banner()
        self.banner.action_clicked.connect(self._retry_lan)
        right_layout.addWidget(self.banner)

        self._stack = QStackedWidget()
        self.live = LivePage(hub, settings)
        self.enroll = EnrollPage(hub, session, settings)
        self.settings_page = SettingsPage(store, settings)
        self._stack.addWidget(self.live)
        self._stack.addWidget(self.enroll)
        self._stack.addWidget(self.settings_page)
        right_layout.addWidget(self._stack, 1)
        root.addWidget(right, 1)

        self.setCentralWidget(central)
        self._nav.setCurrentRow(0)

        self._engine_label = QLabel("模型：未加载")
        self.statusBar().addPermanentWidget(self._engine_label)
        self.statusBar().showMessage("准备就绪")

        self._wire()

        # 会话先预热（不阻塞 UI）
        QTimer.singleShot(80, self._session.warmup_async)

    # ------------------------------------------------------------------ 连接
    def _wire(self) -> None:
        self.live.start_requested.connect(self._session.start)
        self.live.stop_requested.connect(self._session.stop)
        self.live.pause_requested.connect(self._on_pause)
        self.live.lan_toggled.connect(self._toggle_lan)

        self._session.state_changed.connect(self._on_state)
        self._session.stats_ready.connect(self.live.set_stats)
        self._session.message.connect(self._on_message)
        self._session.engine_status.connect(self._on_engine_status)
        self._session.warmup_progress.connect(self._on_warmup)
        self._session.ready_changed.connect(self._on_ready)

        self.enroll.gallery_changed.connect(self._refresh_stats)
        self.settings_page.settings_saved.connect(self._on_settings_saved)
        self.settings_page.reload_requested.connect(self._reload_settings)

        self._gateway.stats_provider = self._session.stats

    # ------------------------------------------------------------------ 导航
    def _on_nav(self, row: int) -> None:
        self._stack.setCurrentIndex(row)
        if row == 1:
            self.enroll.reload_list()

    # ------------------------------------------------------------------ 会话
    def _on_state(self, value: str) -> None:
        state = SessionState(value)
        self.live.set_state(state)
        if state == SessionState.RUNNING:
            self.banner.hide()
        if state == SessionState.READY:
            self._refresh_stats()

    def _on_pause(self, pause: bool) -> None:
        if pause:
            self._session.pause()
        else:
            self._session.resume()

    def _on_message(self, level: str, text: str) -> None:
        if level == "error":
            self.banner.show_message("error", text)
        elif level == "warning":
            self.banner.show_message("warning", text, auto_hide_ms=8000)
        else:
            self.statusBar().showMessage(text, 4000)

    def _on_engine_status(self, description: str, available: bool) -> None:
        self._engine_label.setText(f"模型：{description}")
        if not available:
            self.banner.show_message(
                "warning",
                "模型未加载，当前只能看画面、不能识别。请检查 insightface / onnxruntime 与模型缓存目录。",
            )

    def _on_warmup(self, progress: int, text: str) -> None:
        self.statusBar().showMessage(f"{text}（{progress}%）", 3000)

    def _on_ready(self, ready: bool) -> None:
        if not ready:
            return
        self._refresh_stats()
        if self._settings.lan_enabled:
            self._toggle_lan(True)

    def _refresh_stats(self) -> None:
        self.live.set_stats(self._session.stats)

    # ------------------------------------------------------------------ 局域网
    def _toggle_lan(self, enabled: bool) -> None:
        if enabled:
            self.live.set_lan_state("opening")
            try:
                endpoint = self._gateway.open(
                    self._settings.lan_port, self._settings.lan_bind, self._settings.lan_fps)
            except Exception as exc:  # noqa: BLE001
                self.live.set_lan_state("error", error=str(exc))
                self.banner.show_message("error", str(exc), action="重试")
                return
            self.live.set_lan_state("open", endpoint.url)
            self.statusBar().showMessage(f"局域网已开放：{endpoint.url}", 6000)
        else:
            self._gateway.close()
            self.live.set_lan_state("closed")
            self.statusBar().showMessage("局域网已关闭", 3000)

    def _retry_lan(self) -> None:
        self.banner.hide()
        self._toggle_lan(True)

    # ------------------------------------------------------------------ 设置
    def _on_settings_saved(self, settings: Settings) -> None:
        old = self._settings
        self._settings = settings
        self.enroll.set_settings(settings)
        self.live.set_ui_fps(settings.ui_fps)
        self.live.set_sync(settings.sync_views)
        self._session.apply(settings)
        self._gateway.fps = settings.lan_fps
        if self._gateway.state == "open" and settings.lan_port != old.lan_port:
            self._toggle_lan(False)
            self._toggle_lan(True)
        self.statusBar().showMessage("设置已保存并应用", 4000)

    def _reload_settings(self) -> None:
        settings, warnings = self._store.load()
        self.settings_page.load(settings)
        self._on_settings_saved(settings)
        for text in warnings:
            self.banner.show_message("warning", text, auto_hide_ms=8000)

    # ------------------------------------------------------------------ 关闭
    def closeEvent(self, event) -> None:  # noqa: N802
        try:
            self._session.stop()
        except Exception:
            pass
        try:
            self._gateway.close()
        except Exception:
            pass
        self._hub.close()
        super().closeEvent(event)
