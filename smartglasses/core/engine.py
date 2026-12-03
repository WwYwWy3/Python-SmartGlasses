"""人脸引擎：InsightFace 封装 + 占位实现。

- InsightFace / onnxruntime 采用「懒 import」：没装依赖时程序仍能启动，
  只是降级为 StubEngine，界面给出明确提示，而不是一启动就崩。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np

from ..domain.entities import Detection


class BaseEngine:
    available = False
    description = "未加载"

    def analyze(self, frame: np.ndarray) -> List[Detection]:  # pragma: no cover - 抽象
        raise NotImplementedError


class StubEngine(BaseEngine):
    """占位引擎：不识别，但让整条链路（GUI/局域网/眼镜）可以跑通。"""

    available = False

    def __init__(self, reason: str = "未安装 insightface") -> None:
        self.description = f"占位引擎（{reason}）"

    def analyze(self, frame: np.ndarray) -> List[Detection]:
        return []


class InsightFaceEngine(BaseEngine):
    available = True

    def __init__(self, model: str = "buffalo_l", model_root: str = "~/.insightface",
                 det_size: int = 320, det_thresh: float = 0.5,
                 min_face: int = 40, threads: int = 4) -> None:
        # 懒 import：模块可以安全地在缺依赖的环境里被 import
        import onnxruntime as ort
        from insightface.app import FaceAnalysis

        self._min_face = int(min_face)
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, int(threads))
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        self._app = FaceAnalysis(
            name=model,
            root=str(Path(model_root).expanduser()),
            allowed_modules=["detection", "recognition"],
            providers=["CPUExecutionProvider"],
            sess_options=options,
        )
        self._app.prepare(ctx_id=-1, det_size=(int(det_size), int(det_size)),
                          det_thresh=float(det_thresh))
        self._lock = threading.Lock()  # 推理线程与录入页可能同时调用
        self.description = f"InsightFace {model} · det {det_size} · {threads} 线程"

    def analyze(self, frame: np.ndarray) -> List[Detection]:
        height, width = frame.shape[:2]
        results: List[Detection] = []
        with self._lock:
            faces = self._app.get(frame)
        for face in faces:
            bbox = np.clip(np.asarray(face.bbox, np.float32), 0.0,
                           [width, height, width, height])
            if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
                continue
            big_enough = min(bbox[2:] - bbox[:2]) >= self._min_face
            embedding = None
            if big_enough and face.normed_embedding is not None:
                embedding = np.asarray(face.normed_embedding, np.float32)
            results.append(Detection(bbox=bbox, score=float(face.det_score),
                                     embedding=embedding))
        return results


def create_engine(model: str, model_root: str, det_size: int, det_thresh: float,
                  min_face: int, threads: int) -> Tuple[BaseEngine, Optional[str]]:
    """返回 (engine, error)。失败时给 StubEngine，不抛异常。"""
    try:
        engine = InsightFaceEngine(model, model_root, det_size, det_thresh, min_face, threads)
        return engine, None
    except Exception as exc:  # noqa: BLE001 - 依赖缺失/模型损坏都归到这里
        message = f"{type(exc).__name__}: {exc}"
        return StubEngine(message), message
