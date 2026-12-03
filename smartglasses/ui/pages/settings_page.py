"""界面三：设置（所有超参数，按分组生成，带生效方式标注）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from PyQt5.QtCore import Qt, QUrl, pyqtSignal
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                             QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from ...app.config import (APPLY_APP, APPLY_SESSION, PARAMS, SECTIONS, Param, Settings,
                           SettingsStore)
from ..theme import COLORS, rgba

_BADGE = {
    APPLY_SESSION: ("下次开始", COLORS["amber"]),
    APPLY_APP: ("重启程序", COLORS["red"]),
}


class SettingsPage(QWidget):
    settings_saved = pyqtSignal(object)
    reload_requested = pyqtSignal()

    def __init__(self, store: SettingsStore, settings: Settings,
                 parent: QWidget = None) -> None:
        super().__init__(parent)
        self._store = store
        self._settings = settings
        self._widgets: Dict[str, QWidget] = {}
        self._params: Dict[str, Param] = {p.attr: p for p in PARAMS}
        self._loading = False
        self._dirty = False

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        title = QLabel("设置")
        title.setObjectName("H1")
        root.addWidget(title)
        subtitle = QLabel(f"配置文件：{store.path}")
        subtitle.setObjectName("Muted")
        subtitle.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(subtitle)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        content.setMaximumWidth(1040)  # 表单别拉满超宽屏
        self._form_container = QVBoxLayout(content)
        self._form_container.setContentsMargins(4, 4, 12, 16)
        self._form_container.setSpacing(6)
        self._form_container.setAlignment(Qt.AlignTop)
        scroll.setWidget(content)
        scroll.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        root.addWidget(scroll, 1)

        status_row = QHBoxLayout()
        self.status = QLabel("")
        self.status.setWordWrap(True)
        status_row.addWidget(self.status, 1)
        self.save_btn = QPushButton("保存并应用")
        self.save_btn.setProperty("role", "primary")
        self.save_btn.setEnabled(False)
        self.defaults_btn = QPushButton("恢复默认")
        self.reload_btn = QPushButton("重新加载")
        self.open_btn = QPushButton("打开配置文件")
        self.save_btn.clicked.connect(self._save)
        self.defaults_btn.clicked.connect(self._restore_defaults)
        self.reload_btn.clicked.connect(self.reload_requested.emit)
        self.open_btn.clicked.connect(self._open_config)
        status_row.addWidget(self.save_btn)
        status_row.addWidget(self.defaults_btn)
        status_row.addWidget(self.reload_btn)
        status_row.addWidget(self.open_btn)
        root.addLayout(status_row)

        self._build()
        self.load(settings)

    # ------------------------------------------------------------------ 构建
    def _build(self) -> None:
        current_section: Optional[str] = None
        form: Optional[QFormLayout] = None
        box: Optional[QGroupBox] = None
        for param in PARAMS:
            if param.section != current_section:
                current_section = param.section
                label = dict(SECTIONS).get(param.section, param.section)
                box = QGroupBox(label)
                form = QFormLayout(box)
                form.setSpacing(9)
                form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self._form_container.addWidget(box)
            widget = self._make_widget(param)
            self._widgets[param.attr] = widget
            form.addRow(self._make_label(param), widget)
            if param.help:
                hint = QLabel(param.help)
                hint.setObjectName("Muted")
                hint.setWordWrap(True)
                form.addRow("", hint)
        self._form_container.addStretch(1)

    def _make_label(self, param: Param) -> QWidget:
        row = QWidget()
        row.setObjectName("Transparent")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(6)
        text = QLabel(param.label)
        layout.addWidget(text)
        badge = _BADGE.get(param.apply)
        if badge:
            chip = QLabel(badge[0])
            chip.setStyleSheet(
                f"color:{badge[1]};border:1px solid {rgba(badge[1], 0.35)};border-radius:7px;"
                f"padding:0 6px;font-size:11px;")
            layout.addWidget(chip)
        layout.addStretch(1)
        return row

    def _make_widget(self, param: Param) -> QWidget:
        if param.kind == "bool":
            widget = QCheckBox()
            widget.toggled.connect(self._mark_dirty)
            return widget
        if param.kind == "choice":
            widget = QComboBox()
            for value, text in param.choices:
                widget.addItem(str(text), value)
            widget.currentIndexChanged.connect(self._mark_dirty)
            return widget
        if param.kind == "int":
            widget = QSpinBox()
            widget.setRange(int(param.minimum or 0), int(param.maximum or 1_000_000))
            widget.setSingleStep(int(param.step or 1))
            widget.valueChanged.connect(self._mark_dirty)
            return widget
        if param.kind == "float":
            widget = QDoubleSpinBox()
            widget.setRange(float(param.minimum if param.minimum is not None else -1_000_000),
                            float(param.maximum if param.maximum is not None else 1_000_000))
            widget.setSingleStep(float(param.step or 0.1))
            widget.setDecimals(int(param.decimals))
            widget.valueChanged.connect(self._mark_dirty)
            return widget

        line = QLineEdit()
        line.textChanged.connect(self._mark_dirty)
        if param.kind != "path":
            return line

        container = QWidget()
        container.setObjectName("Transparent")
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(line, 1)
        browse = QPushButton("…")
        browse.setFixedWidth(34)
        browse.clicked.connect(lambda: self._browse(line))
        layout.addWidget(browse)
        return container

    # ------------------------------------------------------------------ 读写
    def load(self, settings: Settings) -> None:
        self._loading = True
        try:
            self._settings = settings
            for param in PARAMS:
                self._set_value(param, getattr(settings, param.attr))
        finally:
            self._loading = False
        self._dirty = False
        self.save_btn.setEnabled(False)
        self.status.setText("已加载配置")
        self.status.setStyleSheet(f"color:{COLORS['muted']};")

    def _set_value(self, param: Param, value: Any) -> None:
        widget = self._widgets[param.attr]
        if param.kind == "bool":
            widget.setChecked(bool(value))
        elif param.kind == "choice":
            index = widget.findData(value)
            if index < 0:
                index = widget.findData(type(value)(param.default))
            widget.setCurrentIndex(max(0, index))
        elif param.kind in ("int", "float"):
            widget.setValue(float(value) if param.kind == "float" else int(value))
        else:
            line = self._line_edit(param)
            line.setText(str(value))

    def _line_edit(self, param: Param) -> QLineEdit:
        widget = self._widgets[param.attr]
        if param.kind == "path":
            return widget.findChildren(QLineEdit)[0]
        return widget  # type: ignore[return-value]

    def _value_of(self, param: Param) -> Any:
        widget = self._widgets[param.attr]
        if param.kind == "bool":
            return widget.isChecked()
        if param.kind == "choice":
            return widget.currentData()
        if param.kind == "int":
            return widget.value()
        if param.kind == "float":
            return widget.value()
        return self._line_edit(param).text()

    def collect(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {"version": 1}
        for section, _ in SECTIONS:
            data[section] = {}
        for param in PARAMS:
            data[param.section][param.key] = self._value_of(param)
        return data

    # ------------------------------------------------------------------ 动作
    def _mark_dirty(self) -> None:
        if self._loading:
            return
        self._dirty = True
        self.save_btn.setEnabled(True)
        self.status.setText("有未保存的修改")
        self.status.setStyleSheet(f"color:{COLORS['amber']};")

    def _save(self) -> None:
        try:
            settings = Settings.from_dict(self.collect()).validate()
        except ValueError as exc:
            self._show_error(str(exc))
            self._focus_invalid(str(exc))
            return
        try:
            self._store.save(settings)
        except (OSError, ValueError) as exc:
            self._show_error(f"保存失败：{exc}")
            return
        self._settings = settings
        self._dirty = False
        self.save_btn.setEnabled(False)
        self.status.setText(f"已保存到 {self._store.path}")
        self.status.setStyleSheet(f"color:{COLORS['green']};")
        self.settings_saved.emit(settings)

    def _restore_defaults(self) -> None:
        self.load(Settings())
        self._dirty = True
        self.save_btn.setEnabled(True)
        self.status.setText("已填入默认值，点「保存并应用」生效")
        self.status.setStyleSheet(f"color:{COLORS['amber']};")

    def _open_config(self) -> None:
        if not self._store.path.exists():
            try:
                self._store.save(self._settings)
            except (OSError, ValueError):
                return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._store.path)))

    def _browse(self, line: QLineEdit) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "选择目录", line.text() or str(Path.home()))
        if path:
            line.setText(path)

    # ------------------------------------------------------------------ 错误提示
    def _show_error(self, message: str) -> None:
        self.status.setText(f"校验未通过：{message}")
        self.status.setStyleSheet(f"color:{COLORS['red']};")

    def _focus_invalid(self, message: str) -> None:
        for param in PARAMS:
            if param.label and param.label in message:
                widget = self._widgets.get(param.attr)
                if widget is not None:
                    widget.setFocus()
                return
