"""实时会话：状态机 + 采集线程 + 推理线程 + 眼镜叠加分发。

线程约定（见架构文档 5.6.3）：
- 本对象（QObject）创建在主线程，所有 signal 都在主线程被接收；
- CaptureWorker / InferenceWorker 是 QThread，只碰 numpy 和 hub，绝不碰 Widget；
- 帧不走 signal：UI 用 QTimer 主动从 FrameHub 拉。
"""

from __future__ import annotations

import threading
import time
from typing import Callable, List, Optional, Tuple

from PyQt5.QtCore import QObject, QThread, pyqtSignal

from ..app.config import Settings, resolve_path
from ..core.camera import FrameSource, SourceSpec
from ..core.engine import BaseEngine, create_engine
from ..core.gallery import Gallery, build as build_gallery
from ..core.hub import FrameHub
from ..core.overlay import Visualizer
from ..core.unknown import UnknownGallery
from ..domain.entities import Annotation, Detection, Match, SessionState
from ..platforms.glasses import GlassesPort, NullGlassesAdapter, build_overlay


def annotation_from(detection: Detection, match: Optional[Match],
                    width: int, height: int) -> Annotation:
    x1, y1, x2, y2 = [float(v) for v in detection.bbox]
    w = max(width, 1)
    h = max(height, 1)
    if match is not None:
        return Annotation(bbox=(x1 / w, y1 / h, (x2 - x1) / w, (y2 - y1) / h),
                          label=match.name, state="known", similarity=match.similarity)
    if detection.embedding is not None:
        return Annotation(bbox=(x1 / w, y1 / h, (x2 - x1) / w, (y2 - y1) / h),
                          label="未知", state="unknown")
    return Annotation(bbox=(x1 / w, y1 / h, (x2 - x1) / w, (y2 - y1) / h),
                      label="人脸过小", state="small")


class CaptureWorker(QThread):
    """只做一件事：把摄像头帧塞进 FrameHub。"""

    failed = pyqtSignal(str)

    def __init__(self, source: FrameSource, hub: FrameHub, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._source = source
        self._hub = hub
        self._stop = threading.Event()

    def request_stop(self) -> None:
        self._stop.set()

    def run(self) -> None:  # noqa: D401 - QThread 约定
        while not self._stop.is_set():
            try:
                frame = self._source.read()
            except Exception as exc:  # noqa: BLE001
                self.failed.emit(f"采集异常：{exc}")
                break
            if frame is None:
                self._stop.wait(0.03)
                continue
            self._hub.publish_raw(frame)


class InferenceWorker(QThread):
    """拉最新帧 → 检测/匹配 → 标注 → 发布；按 analysis_fps 节流。"""

    stats_ready = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, hub: FrameHub, engine: BaseEngine, gallery: Gallery,
                 visualizer: Visualizer, unknown: Optional[UnknownGallery],
                 settings_provider: Callable[[], Settings],
                 paused_provider: Callable[[], bool],
                 overlay_sink: Optional[Callable[[List[Annotation], int, float], None]] = None,
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._hub = hub
        self._engine = engine
        self._gallery = gallery
        self._visualizer = visualizer
        self._unknown = unknown
        self._settings = settings_provider
        self._paused = paused_provider
        self._overlay_sink = overlay_sink
        self._stop = threading.Event()

    def request_stop(self) -> None:
        self._stop.set()

    def run(self) -> None:  # noqa: D401
        last_seq = 0
        last_analysis = 0.0
        analyzed = 0
        infer_ms_total = 0.0
        faces = 0
        window_start = time.perf_counter()
        while not self._stop.is_set():
            packet = self._hub.wait_raw(last_seq, timeout=0.2)
            if packet is None:
                continue
            last_seq = packet.seq
            if self._paused():
                continue
            settings = self._settings()
            interval = 1.0 / max(0.1, settings.analysis_fps)
            now = time.perf_counter()
            if now - last_analysis < interval:
                continue
            last_analysis = now

            started = time.perf_counter()
            try:
                detections = self._engine.analyze(packet.image)

                results: List[Tuple[Detection, Optional[Match]]] = []
                unknown_faces = []
                annotations: List[Annotation] = []
                for detection in detections:
                    match = self._gallery.match(detection.embedding)
                    results.append((detection, match))
                    annotations.append(annotation_from(detection, match,
                                                       packet.width, packet.height))
                    if match is None and detection.embedding is not None:
                        unknown_faces.append((detection.bbox, detection.score,
                                              detection.embedding))

                annotated = self._visualizer.annotate(packet.image, results)
                self._hub.publish_annotated(annotated, packet.image)

                if self._unknown is not None:
                    try:
                        self._unknown.update(packet.image, unknown_faces, time.time())
                    except Exception:  # noqa: BLE001 - 落盘失败不影响识别
                        pass

                if self._overlay_sink is not None:
                    self._overlay_sink(annotations, packet.seq, packet.ts)

                infer_ms_total += (time.perf_counter() - started) * 1000.0
                analyzed += 1
                faces = len(results)
            except Exception as exc:  # noqa: BLE001 - 单帧失败不应杀死整条流水线
                self.failed.emit(f"推理异常：{exc}")
                continue

            elapsed = time.perf_counter() - window_start
            if elapsed >= 1.0:
                self.stats_ready.emit({
                    "analysis_fps": analyzed / elapsed,
                    "inference_ms": infer_ms_total / max(analyzed, 1),
                    "faces": faces,
                    "analyzed": analyzed,
                    "unknown_saved": getattr(self._unknown, "saved", 0),
                })
                analyzed = 0
                infer_ms_total = 0.0
                window_start = time.perf_counter()


class LiveSession(QObject):
    state_changed = pyqtSignal(str)
    stats_ready = pyqtSignal(dict)
    message = pyqtSignal(str, str)          # level, text
    warmup_progress = pyqtSignal(int, str)
    ready_changed = pyqtSignal(bool)
    engine_status = pyqtSignal(str, bool)   # description, available

    # 内部信号：从工作线程回到主线程（AutoConnection 会自动排队）
    _source_ready = pyqtSignal(int)
    _source_failed = pyqtSignal(int, str)

    def __init__(self, settings: Settings, hub: FrameHub,
                 parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._hub = hub
        self._state = SessionState.IDLE
        self._paused = False
        self._engine: BaseEngine = BaseEngine()
        self._engine_error = ""
        self._gallery = Gallery()
        self._visualizer = Visualizer()
        self._unknown: Optional[UnknownGallery] = None
        self._source: Optional[FrameSource] = None
        self._capture: Optional[CaptureWorker] = None
        self._inference: Optional[InferenceWorker] = None
        self._warm_thread: Optional[threading.Thread] = None
        self._ready = False
        self._generation = 0
        self._glasses: GlassesPort = NullGlassesAdapter()
        self._source_name = ""
        self._stats = {"analysis_fps": 0.0, "inference_ms": 0.0, "faces": 0,
                       "unknown_saved": 0, "library": 0}
        self._source_ready.connect(self._on_source_opened)
        self._source_failed.connect(self._on_source_failed)

    # ------------------------------------------------------------------ 属性
    @property
    def state(self) -> SessionState:
        return self._state

    @property
    def gallery(self) -> Gallery:
        return self._gallery

    @property
    def engine(self) -> BaseEngine:
        return self._engine

    @property
    def hub(self) -> FrameHub:
        return self._hub

    @property
    def stats(self) -> dict:
        data = dict(self._stats)
        data["library"] = len(self._gallery)
        data["source"] = self._source_name
        return data

    @property
    def paused(self) -> bool:
        return self._paused

    def settings(self) -> Settings:
        return self._settings

    def engine_error(self) -> str:
        return self._engine_error

    def set_glasses(self, glasses: GlassesPort) -> None:
        self._glasses = glasses

    # ------------------------------------------------------------------ 预热
    def warmup_async(self) -> None:
        """后台加载模型与底库；期间 UI 完全可用。"""
        if self._warm_thread is not None:
            return
        self._set_state(SessionState.WARMING)
        self._warm_thread = threading.Thread(target=self._warmup, daemon=True,
                                             name="warmup")
        self._warm_thread.start()

    def _warmup(self) -> None:
        settings = self._settings
        self.warmup_progress.emit(5, "加载模型…")
        engine, error = create_engine(
            settings.model, settings.model_root, settings.det_size,
            settings.det_thresh, settings.min_face, settings.threads)
        self._engine = engine
        self._engine_error = error or ""
        self.engine_status.emit(engine.description, engine.available)
        self.warmup_progress.emit(35, "建立人脸库…")

        try:
            self._gallery = build_gallery(
                engine, resolve_path(settings.library), resolve_path(settings.cache_dir),
                settings.model, settings.use_cache,
                progress=lambda pct, text: self.warmup_progress.emit(35 + int(pct * 0.6), text))
        except Exception as exc:  # noqa: BLE001
            self._gallery = Gallery()
            self.message.emit("warning", f"人脸库读取失败：{exc}")

        self.warmup_progress.emit(95, "初始化未知人脸库…")
        try:
            self._unknown = UnknownGallery(
                resolve_path(settings.unknown_dir), settings.unknown_interval,
                settings.unknown_dedupe, settings.unknown_enabled)
        except Exception as exc:  # noqa: BLE001
            self._unknown = None
            self.message.emit("warning", f"未知人脸库不可用：{exc}")

        self._ready = True
        self.warmup_progress.emit(100, "就绪")
        self.ready_changed.emit(True)
        self._set_state(SessionState.READY)
        if error:
            self.message.emit("warning", f"模型未加载，将只显示画面不做识别（{error}）")

    # ------------------------------------------------------------------ 启停
    def start(self) -> None:
        if not self._ready:
            self.message.emit("warning", "模型尚未就绪，请稍候")
            return
        if self._state in (SessionState.RUNNING, SessionState.PAUSED,
                           SessionState.SCANNING, SessionState.CONNECTING):
            return
        self._paused = False
        self._hub.clear()
        self._generation += 1
        self._set_state(SessionState.SCANNING)
        threading.Thread(target=self._open_source, args=(self._generation,),
                         daemon=True, name="open-source").start()

    def _open_source(self, generation: int) -> None:
        settings = self._settings
        spec = SourceSpec(kind=settings.source_type, value=settings.source_value,
                          scan_timeout=settings.scan_timeout,
                          capture_width=settings.capture_width)
        try:
            self._set_state(SessionState.CONNECTING)
            source = FrameSource(spec)
            source.open(progress=lambda pct, text: self.message.emit("info", text))
        except Exception as exc:  # noqa: BLE001
            self._source_failed.emit(generation, str(exc))
            return
        if generation != self._generation:  # 用户已经点过「停止」
            source.close()
            return
        self._source = source
        self._source_name = source.name
        self._source_ready.emit(generation)

    def _on_source_opened(self, generation: int) -> None:
        if generation != self._generation or self._source is None:
            return
        self._capture = CaptureWorker(self._source, self._hub)
        self._capture.failed.connect(lambda text: self.message.emit("error", text))
        self._inference = InferenceWorker(
            hub=self._hub, engine=self._engine, gallery=self._gallery,
            visualizer=self._visualizer, unknown=self._unknown,
            settings_provider=self.settings, paused_provider=lambda: self._paused,
            overlay_sink=self._publish_overlay)
        self._inference.stats_ready.connect(self._on_stats)
        self._inference.failed.connect(lambda text: self.message.emit("error", text))
        self._capture.start()
        self._inference.start()
        self._set_state(SessionState.RUNNING)
        self.message.emit("info", f"已连接 {self._source_name}")

    def _on_source_failed(self, generation: int, text: str) -> None:
        if generation != self._generation:
            return
        self._source = None
        self._set_state(SessionState.ERROR)
        self.message.emit("error", text)

    def pause(self) -> None:
        if self._state != SessionState.RUNNING:
            return
        self._paused = True
        self._set_state(SessionState.PAUSED)

    def resume(self) -> None:
        if self._state != SessionState.PAUSED:
            return
        self._paused = False
        self._set_state(SessionState.RUNNING)

    def stop(self) -> None:
        self._generation += 1  # 让还在扫描中的启动线程失效
        capture, inference = self._capture, self._inference
        self._capture = self._inference = None
        if inference is not None:
            inference.request_stop()
        if capture is not None:
            capture.request_stop()
        if inference is not None:
            inference.wait(1500)
        if capture is not None:
            capture.wait(1500)
        if self._source is not None:
            self._source.close()
            self._source = None
        self._source_name = ""
        self._paused = False
        self._hub.clear()
        self._set_state(SessionState.READY if self._ready else SessionState.IDLE)
        self.message.emit("info", "已停止")

    # ------------------------------------------------------------------ 热更新
    def apply(self, settings: Settings) -> None:
        """运行期应用新配置：热参数立刻生效，冷参数等下次开始。"""
        cold = [p.label for p in settings.changed_fields(self._settings)
                if p.apply != "live"]
        self._settings = settings
        self._gallery.set_thresholds(settings.match_thresh, settings.match_margin)
        if self._unknown is not None:
            self._unknown.configure(settings.unknown_interval, settings.unknown_dedupe,
                                    settings.unknown_enabled)
        if cold:
            self.message.emit("info", "以下参数将在下次「开始检测」生效：" + "、".join(cold))

    def set_engine_result(self, engine: BaseEngine) -> None:
        """录入后由外部替换引擎（一般不需要）。"""
        self._engine = engine

    # ------------------------------------------------------------------ 内部
    def _publish_overlay(self, annotations: List[Annotation], seq: int, ts: float) -> None:
        try:
            self._glasses.render(build_overlay(seq, ts, annotations))
        except Exception:  # noqa: BLE001 - 眼镜不可用不能影响主流程
            pass

    def _on_stats(self, data: dict) -> None:
        self._stats.update(data)
        self.stats_ready.emit(self.stats)

    def _set_state(self, state: SessionState) -> None:
        if self._state == state:
            return
        self._state = state
        self.state_changed.emit(state.value)
