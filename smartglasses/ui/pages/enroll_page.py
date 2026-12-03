"""界面二：人脸库（新增 / 列表 / 删除）。"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import (QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                             QPushButton, QRadioButton, QVBoxLayout, QWidget)

from ...app.config import Settings, resolve_path
from ...core.hub import FrameHub
from ...features.enroll_service import EnrollService, Validation
from ...features.live_session import LiveSession
from ..theme import COLORS


class EnrollPage(QWidget):
    gallery_changed = pyqtSignal()

    _validation_done = pyqtSignal(object)
    _save_done = pyqtSignal(bool, str)

    def __init__(self, hub: FrameHub, session: LiveSession, settings: Settings,
                 parent: QWidget = None) -> None:
        super().__init__(parent)
        self._hub = hub
        self._session = session
        self._settings = settings
        self._image: Optional[np.ndarray] = None
        self._validation: Optional[Validation] = None
        self._busy = False

        root = QHBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(14)

        # ------------------------------------------------------------ 左：录入表单
        form_box = QGroupBox("新增人脸")
        form = QFormLayout(form_box)
        form.setSpacing(10)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("例如：张三（会作为目录名）")
        self.name_edit.textChanged.connect(self._refresh_buttons)
        form.addRow("姓名", self.name_edit)

        self.radio_file = QRadioButton("选择图片")
        self.radio_capture = QRadioButton("从当前画面抓拍")
        self.radio_file.setChecked(True)
        source_row = QWidget()
        source_row.setObjectName("Transparent")
        source_layout = QHBoxLayout(source_row)
        source_layout.setContentsMargins(0, 0, 0, 0)
        source_layout.addWidget(self.radio_file)
        source_layout.addWidget(self.radio_capture)
        source_layout.addStretch(1)
        form.addRow("来源", source_row)

        buttons = QHBoxLayout()
        self.choose_btn = QPushButton("选择图片…")
        self.capture_btn = QPushButton("抓拍")
        self.choose_btn.clicked.connect(self._choose_file)
        self.capture_btn.clicked.connect(self._capture)
        buttons.addWidget(self.choose_btn)
        buttons.addWidget(self.capture_btn)
        buttons.addStretch(1)
        form.addRow("", self._wrap(buttons))

        self.preview = QLabel("尚未选择图片")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setFixedHeight(240)
        self.preview.setStyleSheet(
            f"background:#0f141a;border:1px dashed {COLORS['border']};border-radius:8px;color:{COLORS['muted']};")
        form.addRow(self.preview)

        self.validation_label = QLabel("")
        self.validation_label.setWordWrap(True)
        self.validation_label.setObjectName("Muted")
        form.addRow(self.validation_label)

        actions = QHBoxLayout()
        self.save_btn = QPushButton("保存并入库")
        self.save_btn.setProperty("role", "primary")
        self.save_btn.setEnabled(False)
        self.clear_btn = QPushButton("清空")
        self.save_btn.clicked.connect(self._save)
        self.clear_btn.clicked.connect(self._reset_form)
        actions.addWidget(self.save_btn)
        actions.addWidget(self.clear_btn)
        actions.addStretch(1)
        form.addRow("", self._wrap(actions))

        hint = QLabel("要求：恰好 1 张正脸、边长 ≥ 最小人脸、尽量清晰。保存后立即生效。")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        form.addRow(hint)

        root.addWidget(form_box, 3)

        # ------------------------------------------------------------ 右：已录入
        list_box = QGroupBox("已录入")
        list_layout = QVBoxLayout(list_box)
        self.empty_label = QLabel("还没有录入任何人脸。\n左侧选择图片或从画面抓拍后保存即可。")
        self.empty_label.setObjectName("Muted")
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setWordWrap(True)
        list_layout.addWidget(self.empty_label)
        self.list = QListWidget()
        self.list.itemSelectionChanged.connect(self._refresh_buttons)
        list_layout.addWidget(self.list, 1)
        bottom = QHBoxLayout()
        self.delete_btn = QPushButton("删除所选")
        self.delete_btn.setProperty("role", "danger")
        self.delete_btn.setEnabled(False)
        self.delete_btn.clicked.connect(self._delete_selected)
        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.clicked.connect(self.reload_list)
        bottom.addWidget(self.delete_btn)
        bottom.addWidget(self.refresh_btn)
        bottom.addStretch(1)
        list_layout.addLayout(bottom)
        root.addWidget(list_box, 4)

        self._validation_done.connect(self._on_validation)
        self._save_done.connect(self._on_save_done)
        self.reload_list()

    # ------------------------------------------------------------------ 列表
    def _service(self) -> EnrollService:
        return EnrollService(self._session.engine, self._session.gallery,
                             resolve_path(self._settings.library),
                             resolve_path(self._settings.cache_dir),
                             self._settings.model)

    def set_settings(self, settings: Settings) -> None:
        """设置页保存后同步过来（库目录/模型可能变了）。"""
        self._settings = settings
        self.reload_list()

    def reload_list(self) -> None:
        self.list.clear()
        try:
            people = self._service().people()
        except Exception:  # noqa: BLE001
            people = []
        for person in people:
            item = QListWidgetItem(f"{person.name}    ({person.count} 张)")
            item.setData(Qt.UserRole, person.name)
            self.list.addItem(item)
        self.empty_label.setVisible(not people)
        self.list.setVisible(bool(people))
        self.list.setEnabled(bool(people))
        self._refresh_buttons()

    # ------------------------------------------------------------------ 取图
    def _choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择人脸图片", "",
            "图片 (*.jpg *.jpeg *.png *.bmp *.webp)")
        if not path:
            return
        data = np.fromfile(path, dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
        if image is None:
            QMessageBox.warning(self, "读取失败", "图片无法读取")
            return
        self._set_image(image)

    def _capture(self) -> None:
        packet = self._hub.raw()
        if packet is None:
            QMessageBox.information(self, "没有画面", "请先在「实时监控」页开始检测")
            return
        self._set_image(packet.image.copy())

    def _set_image(self, image: np.ndarray) -> None:
        self._image = image
        self._validation = None
        self.validation_label.setText("正在检测…")
        self.validation_label.setStyleSheet(f"color:{COLORS['muted']};")
        self._show_preview(image)
        self._refresh_buttons()
        self.start_validation(image)

    def start_validation(self, image: np.ndarray) -> None:
        def work() -> None:
            try:
                result = self._service().validate(image, self._settings.min_face)
            except Exception as exc:  # noqa: BLE001
                result = Validation(False, f"校验失败：{exc}")
            self._validation_done.emit(result)
        threading.Thread(target=work, daemon=True).start()

    def _on_validation(self, result: Validation) -> None:
        if self._image is None:
            return
        self._validation = result
        color = COLORS["green"] if result.ok else COLORS["red"]
        icon = "✓" if result.ok else "✗"
        self.validation_label.setText(f"{icon} {result.message}")
        self.validation_label.setStyleSheet(f"color:{color};")
        self._refresh_buttons()

    def _show_preview(self, image: np.ndarray) -> None:
        frame = np.ascontiguousarray(image)
        height, width = frame.shape[:2]
        qimage = QImage(frame.data, width, height, int(frame.strides[0]), QImage.Format_BGR888)
        target_w = max(80, self.preview.width() - 12)
        target_h = max(80, self.preview.height() - 12)
        pixmap = QPixmap.fromImage(qimage).scaled(
            target_w, target_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.preview.setPixmap(pixmap)

    # ------------------------------------------------------------------ 保存/删除
    def _save(self) -> None:
        name = self.name_edit.text().strip()
        if not name or self._image is None or not self._validation or not self._validation.ok:
            return
        service = self._service()
        exists = any(p.name == name for p in service.people())
        overwrite = False
        if exists:
            choice = QMessageBox.question(
                self, "已存在",
                f"「{name}」已存在。\n是：覆盖（先删除旧数据）\n否：追加一张照片",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
            if choice == QMessageBox.Cancel:
                return
            overwrite = choice == QMessageBox.Yes

        self._busy = True
        self._refresh_buttons()
        image = self._image.copy()

        def work() -> None:
            try:
                saved, path = service.add(name, image, allow_existing=True, overwrite=overwrite)
                self._save_done.emit(True, f"已保存「{saved}」→ {path.name}")
            except Exception as exc:  # noqa: BLE001
                self._save_done.emit(False, str(exc))
        threading.Thread(target=work, daemon=True).start()

    def _on_save_done(self, ok: bool, message: str) -> None:
        self._busy = False
        self._refresh_buttons()
        if ok:
            self._reset_form()
            self.reload_list()
            self.gallery_changed.emit()
            QMessageBox.information(self, "成功", message)
        else:
            QMessageBox.warning(self, "保存失败", message)

    def _delete_selected(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        name = item.data(Qt.UserRole)
        if QMessageBox.question(self, "删除", f"确定删除「{name}」的全部照片与特征？") != QMessageBox.Yes:
            return
        try:
            self._service().remove(name)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "删除失败", str(exc))
            return
        self.reload_list()
        self.gallery_changed.emit()

    # ------------------------------------------------------------------ 其它
    def _reset_form(self) -> None:
        self._image = None
        self._validation = None
        self.name_edit.clear()
        self.preview.setPixmap(QPixmap())
        self.preview.setText("尚未选择图片")
        self.validation_label.setText("")
        self._refresh_buttons()

    def _refresh_buttons(self) -> None:
        has_image = self._image is not None
        valid = bool(self._validation and self._validation.ok)
        name = bool(self.name_edit.text().strip())
        running = self._session.state.value in ("running", "paused")
        self.choose_btn.setEnabled(not self._busy and self.radio_file.isChecked())
        self.capture_btn.setEnabled(not self._busy and self.radio_capture.isChecked() and running)
        self.save_btn.setEnabled(not self._busy and has_image and valid and name)
        self.clear_btn.setEnabled(not self._busy)
        self.delete_btn.setEnabled(not self._busy and self.list.currentItem() is not None)
        self.name_edit.setEnabled(not self._busy)

    @staticmethod
    def _wrap(layout) -> QWidget:
        widget = QWidget()
        widget.setObjectName("Transparent")
        widget.setLayout(layout)
        return widget
