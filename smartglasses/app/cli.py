"""命令行入口：默认起 GUI，--headless 则跑无界面服务模式。"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import List, Optional

from .config import Settings, SettingsStore, resolve_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="smartglasses",
        description="SmartGlasses 人脸识别（PyQt5 桌面端 / 无界面服务端）")
    parser.add_argument("--config", type=Path, default=None,
                        help="配置文件路径（默认用系统配置目录）")
    parser.add_argument("--headless", action="store_true",
                        help="不启动 GUI，直接采集 + 识别 + 局域网预览")
    parser.add_argument("--doctor", action="store_true",
                        help="检查当前解释器的依赖与环境（pip list 有却报缺失时用它）")
    parser.add_argument("--library", type=str, default=None, help="临时覆盖人脸库目录")
    parser.add_argument("--version", action="store_true", help="打印版本后退出")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.version:
        from .. import __version__
        print(__version__)
        return 0
    if args.doctor:
        from .diagnostics import doctor
        return doctor()

    store = SettingsStore(args.config)
    settings, warnings = store.load()
    for text in warnings:
        print(f"[config] {text}")
    if args.library:
        settings.library = args.library

    if args.headless:
        return run_headless(settings)
    return run_gui(store, settings)


# ---------------------------------------------------------------------- GUI

def run_gui(store: SettingsStore, settings: Settings) -> int:
    try:
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QApplication
    except Exception as exc:  # noqa: BLE001 - DLL 缺失也是 ImportError，要区分提示
        from .diagnostics import explain_import_error
        print(explain_import_error(exc), file=sys.stderr)
        return 2

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("SmartGlasses")

    from .container import build_context
    from ..ui.main_window import MainWindow

    context = build_context(store.path, settings)
    window = MainWindow(context.store, context.settings, context.hub,
                        context.session, context.gateway)
    window.show()
    return app.exec_()


# ---------------------------------------------------------------------- 无界面

def run_headless(settings: Settings) -> int:
    try:
        sys.stdout.reconfigure(line_buffering=True)  # 重定向到文件时也能实时看到日志
    except AttributeError:
        pass
    from ..core.camera import FrameSource, SourceSpec
    from ..core.engine import create_engine
    from ..core.gallery import build
    from ..core.hub import FrameHub
    from ..core.overlay import Visualizer
    from ..core.unknown import UnknownGallery
    from ..platforms.lan_gateway import LanGateway

    print("[init] 加载模型 …")
    engine, error = create_engine(settings.model, settings.model_root, settings.det_size,
                                  settings.det_thresh, settings.min_face, settings.threads)
    if error:
        print(f"[warn] 模型不可用：{error}")

    print("[init] 建立人脸库 …")
    gallery = build(engine, resolve_path(settings.library), resolve_path(settings.cache_dir),
                    settings.model, settings.use_cache,
                    progress=lambda pct, text: print(f"[gallery] {text}"))
    print(f"[init] 底库 {len(gallery)} 条")

    unknown = UnknownGallery(resolve_path(settings.unknown_dir), settings.unknown_interval,
                             settings.unknown_dedupe, settings.unknown_enabled)
    hub = FrameHub()
    gateway = LanGateway(hub)
    gateway.fps = settings.lan_fps

    spec = SourceSpec(kind=settings.source_type, value=settings.source_value,
                      scan_timeout=settings.scan_timeout,
                      capture_width=settings.capture_width)
    source = FrameSource(spec)
    print("[camera] 打开视频源 …")
    source.open(progress=lambda pct, text: print(f"[camera] {text}"))
    print(f"[camera] {source.name} {source.width}x{source.height}")

    stats = {"library": len(gallery), "faces": 0, "unknown_saved": 0,
             "analysis_fps": 0.0, "source": source.name}
    gateway.stats_provider = lambda: dict(stats)

    if settings.lan_enabled:
        endpoint = gateway.open(settings.lan_port, settings.lan_bind, settings.lan_fps)
        print(f"[lan] {endpoint.url}")
        print("[lan] 手机浏览器打开上面的地址即可观看")

    visualizer = Visualizer()
    interval = 1.0 / max(0.1, settings.analysis_fps)
    last = 0.0
    frames = 0
    started = time.perf_counter()
    try:
        while True:
            frame = source.read()
            if frame is None:
                if source.finished:
                    print("[camera] 视频文件播放结束")
                    break
                time.sleep(0.01)
                continue
            hub.publish_raw(frame)
            now = time.perf_counter()
            if now - last < interval:
                continue
            last = now
            detections = engine.analyze(frame)
            results = []
            unknown_faces = []
            for detection in detections:
                match = gallery.match(detection.embedding)
                results.append((detection, match))
                if match is None and detection.embedding is not None:
                    unknown_faces.append((detection.bbox, detection.score, detection.embedding))
            annotated = visualizer.annotate(frame, results)
            hub.publish_annotated(annotated, frame)
            unknown.update(frame, unknown_faces, time.time())
            frames += 1
            elapsed = time.perf_counter() - started
            stats.update({"faces": len(results), "unknown_saved": unknown.saved})
            if elapsed >= 1.0:  # 窗口太短时 fps 会失真，1 秒后才更新
                stats["analysis_fps"] = frames / elapsed
            if elapsed >= 5.0:
                print(f"[stats] {frames / elapsed:.1f} fps · 底库 {len(gallery)} · "
                      f"画面 {len(results)} 人 · 未知截图 {unknown.saved}")
                frames, started = 0, time.perf_counter()
    except KeyboardInterrupt:
        print("\n[exit] 已停止")
    finally:
        gateway.close()
        source.close()
        hub.close()
    return 0
