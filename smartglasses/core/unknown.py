"""未知人脸库：按固定间隔采样、用人脸特征去重、落盘 + 索引。"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np


class UnknownGallery:
    """注意：去重矩阵只保留本次运行期间的特征（不做跨进程缓存），
    这样实现简单、也不会因为换模型而出现维度错乱。"""

    def __init__(self, directory: Path, interval: float, dedupe: float = 0.45,
                 enabled: bool = True) -> None:
        self._dir = Path(directory).expanduser()
        self._interval = max(0.1, float(interval))
        self._dedupe = float(dedupe)
        self.enabled = bool(enabled)
        self._lock = threading.Lock()
        self._matrix = np.empty((0, 0), np.float32)
        self._last_saved = -1e9
        self.saved = 0
        if self.enabled:
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise RuntimeError(f"无法创建未知人脸目录 {self._dir}: {exc}") from exc
        self._index = self._dir / "index.jsonl"

    @property
    def directory(self) -> Path:
        return self._dir

    def configure(self, interval: float, dedupe: float, enabled: bool) -> None:
        with self._lock:
            self._interval = max(0.1, float(interval))
            self._dedupe = float(dedupe)
            self.enabled = bool(enabled)

    def update(self, frame: np.ndarray,
               faces: Sequence[Tuple[np.ndarray, float, np.ndarray]], now: float) -> None:
        if not self.enabled or not faces:
            return
        with self._lock:
            if now - self._last_saved < self._interval:
                return
            self._last_saved = now
            for index, (bbox, score, embedding) in enumerate(faces, 1):
                if self._duplicate(embedding):
                    continue
                name = self._save(frame, bbox, score, index, now)
                if name:
                    self.saved += 1
                    self._remember(embedding)

    # ------------------------------------------------------------------ 内部
    def _duplicate(self, embedding: np.ndarray) -> bool:
        if self._dedupe <= 0 or self._matrix.size == 0:
            return False
        if self._matrix.shape[1] != embedding.size:
            self._matrix = np.empty((0, 0), np.float32)
            return False
        return float(np.max(self._matrix @ embedding)) >= self._dedupe

    def _remember(self, embedding: np.ndarray) -> None:
        row = np.asarray(embedding, np.float32).reshape(1, -1)
        self._matrix = row if self._matrix.size == 0 else np.vstack([self._matrix, row])
        if self._matrix.shape[0] > 2000:  # 防止长时间运行内存无限增长
            self._matrix = self._matrix[-2000:]

    def _save(self, frame: np.ndarray, bbox: np.ndarray, score: float,
              index: int, now: float) -> Optional[str]:
        height, width = frame.shape[:2]
        pad = 0.25 * float(min(bbox[2] - bbox[0], bbox[3] - bbox[1]))
        x1 = max(0, int(bbox[0] - pad))
        y1 = max(0, int(bbox[1] - pad))
        x2 = min(width, int(bbox[2] + pad))
        y2 = min(height, int(bbox[3] + pad))
        crop = frame[y1:y2, x1:x2]
        if crop.size == 0:
            return None
        stamp = datetime.fromtimestamp(now).strftime("%Y%m%d_%H%M%S_%f")[:-3]
        name = f"unknown_{stamp}_{index}.jpg"
        ok, buffer = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 92])
        if not ok:
            return None
        try:
            (self._dir / name).write_bytes(buffer.tobytes())
            record = {
                "time": datetime.fromtimestamp(now).isoformat(timespec="milliseconds"),
                "file": name,
                "face": index,
                "score": round(score, 4),
                "bbox": [round(float(v), 1) for v in bbox],
            }
            with self._index.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            return None
        return name
