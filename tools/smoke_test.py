"""离屏冒烟测试：不需要显示器，也不需要摄像头 / 模型。

    python tools/smoke_test.py

它会：
1. 用临时配置建出主窗口（模型缺失会降级为占位引擎）；
2. 等预热完成，依次切到三个页面并截图到 .smoke/；
3. 开一次局域网端口再关掉；
4. 用一个不存在的视频源触发"开始检测"，验证错误路径。

任何断言失败都会以非 0 退出，可直接挂到 CI。
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import Qt  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

SHOTS = ROOT / ".smoke"


def pump(app: QApplication, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


def main() -> int:
    from smartglasses.app.config import Settings
    from smartglasses.app.container import build_context
    from smartglasses.ui.main_window import MainWindow

    SHOTS.mkdir(exist_ok=True)
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    app = QApplication(sys.argv[:1])

    with tempfile.TemporaryDirectory() as tmp:
        config = Path(tmp) / "config.json"
        settings = Settings()
        settings.source_type = "usb"
        settings.source_value = "999"      # 必然打不开，用于验证错误路径
        settings.lan_port = 18090
        settings.library = str(Path(tmp) / "faces")
        settings.unknown_dir = str(Path(tmp) / "unknown")
        settings.cache_dir = str(Path(tmp) / "cache")

        context = build_context(config, settings)
        window = MainWindow(context.store, context.settings, context.hub,
                            context.session, context.gateway)
        window.show()
        pump(app, 0.3)

        # 等预热（模型缺失时 create_engine 会立即返回占位引擎）
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not context.session._ready:  # noqa: SLF001
            pump(app, 0.1)
        assert context.session._ready, "预热超时"  # noqa: SLF001
        print("[smoke] 预热完成，引擎：", context.session.engine.description)

        for index, name in enumerate(("live", "enroll", "settings")):
            window._nav.setCurrentRow(index)  # noqa: SLF001
            pump(app, 0.25)
            path = SHOTS / f"{name}.png"
            assert window.grab().save(str(path)), f"截图失败：{path}"
            print("[smoke] 截图", path.name, window.size().width(), "x", window.size().height())

        # 按钮禁用规则
        window._nav.setCurrentRow(0)  # noqa: SLF001
        pump(app, 0.1)
        assert window.live.start_btn.isEnabled(), "就绪态下开始按钮应可用"
        assert not window.live.pause_btn.isEnabled(), "就绪态下暂停按钮应禁用"
        assert not window.live.stop_btn.isEnabled(), "就绪态下停止按钮应禁用"

        # 局域网开关
        window._toggle_lan(True)  # noqa: SLF001
        pump(app, 0.2)
        assert context.gateway.state == "open", context.gateway.error
        assert window.live.lan._copy.isEnabled(), "局域网打开后复制按钮应可用"
        print("[smoke] 局域网:", context.gateway.endpoint.url)
        window._toggle_lan(False)  # noqa: SLF001
        pump(app, 0.2)
        assert context.gateway.state == "closed", "局域网未关闭"

        # 错误路径：打不开的视频源
        window.live.start_btn.click()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and context.session.state.value not in ("error", "ready"):
            pump(app, 0.1)
        assert context.session.state.value == "error", f"预期 error，实际 {context.session.state}"
        print("[smoke] 错误路径正常，状态：", context.session.state.label)

        # 设置页保存
        window._nav.setCurrentRow(2)  # noqa: SLF001
        pump(app, 0.1)
        page = window.settings_page
        page._widgets["analysis_fps"].setValue(2.5)  # noqa: SLF001
        pump(app, 0.05)
        assert page.save_btn.isEnabled(), "改动后保存按钮应可用"
        page.save_btn.click()
        pump(app, 0.2)
        assert context.store.path.exists(), "配置文件未写入"
        print("[smoke] 设置已保存到", context.store.path)

        window.close()
        pump(app, 0.3)
    print("[smoke] 全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
