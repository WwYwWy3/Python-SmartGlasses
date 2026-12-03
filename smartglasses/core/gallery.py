"""人脸底库：余弦相似度 + 阈值 + margin，支持运行期增量增删。"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from ..domain.entities import Detection, Match

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
EMBED_DIM = 512

ProgressFn = Optional[Callable[[int, str], None]]


def read_image(path: Path) -> np.ndarray:
    data = np.fromfile(str(path), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    if image is None:
        raise ValueError(f"图片无法读取：{path}")
    return image


def identity_of(path: Path, root: Path) -> str:
    """子目录名优先（一人一目录），否则用文件名。"""
    try:
        relative = path.relative_to(root)
    except ValueError:
        return path.stem
    return relative.parts[0] if len(relative.parts) > 1 else path.stem


@dataclass
class Person:
    name: str
    count: int


class Gallery:
    def __init__(self, names: Optional[List[str]] = None,
                 embeddings: Optional[np.ndarray] = None,
                 threshold: float = 0.35, margin: float = 0.10) -> None:
        self._names: List[str] = list(names or [])
        if embeddings is None or np.size(embeddings) == 0:
            self._matrix = np.empty((0, EMBED_DIM), np.float32)
        else:
            self._matrix = np.ascontiguousarray(embeddings, np.float32)
        self.threshold = float(threshold)
        self.margin = float(margin)
        # 录入页在后台线程增删，推理线程同时在读，必须加锁
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ 查询
    def __len__(self) -> int:
        with self._lock:
            return len(self._names)

    @property
    def names(self) -> List[str]:
        with self._lock:
            return list(self._names)

    @property
    def matrix(self) -> np.ndarray:
        with self._lock:
            return self._matrix.copy()

    def people(self) -> List[Person]:
        with self._lock:
            counts: Dict[str, int] = {}
            for name in self._names:
                counts[name] = counts.get(name, 0) + 1
            return [Person(name, count) for name, count in sorted(counts.items())]

    def match(self, embedding: Optional[np.ndarray]) -> Optional[Match]:
        if embedding is None:
            return None
        with self._lock:
            if not self._names or self._matrix.size == 0:
                return None
            scores = self._matrix @ embedding
            best = int(np.argmax(scores))
            best_score = float(scores[best])
            if best_score < self.threshold:
                return None
            if scores.size > 1:
                second = float(np.max(np.delete(scores, best)))
                if best_score - second < self.margin:
                    return None
            return Match(self._names[best], best_score)

    # ------------------------------------------------------------------ 修改
    def add(self, name: str, embedding: np.ndarray) -> None:
        row = np.asarray(embedding, np.float32).reshape(1, -1)
        with self._lock:
            if self._matrix.size and self._matrix.shape[1] != row.shape[1]:
                self._names.clear()
                self._matrix = np.empty((0, row.shape[1]), np.float32)
            self._names.append(name)
            self._matrix = row if self._matrix.size == 0 else np.vstack([self._matrix, row])

    def remove(self, name: str) -> int:
        with self._lock:
            keep = [i for i, value in enumerate(self._names) if value != name]
            removed = len(self._names) - len(keep)
            if not removed:
                return 0
            self._names = [self._names[i] for i in keep]
            if keep:
                self._matrix = self._matrix[keep]
            else:
                dim = self._matrix.shape[1] if self._matrix.ndim == 2 else EMBED_DIM
                self._matrix = np.empty((0, dim), np.float32)
            return removed

    def set_thresholds(self, threshold: float, margin: float) -> None:
        with self._lock:
            self.threshold = float(threshold)
            self.margin = float(margin)


# ---------------------------------------------------------------------- 构建/缓存

def library_files(root: Path) -> List[Path]:
    if not root.is_dir():
        return []
    return sorted(path for path in root.rglob("*")
                  if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES)


def fingerprint(root: Path, model: str) -> str:
    payload = {"model": model,
               "files": [[str(p), p.stat().st_mtime_ns, p.stat().st_size]
                         for p in library_files(root)]}
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def cache_path(cache_dir: Path, model: str) -> Path:
    return Path(cache_dir).expanduser() / f"gallery_{model}.npz"


def invalidate_cache(cache_dir: Path, model: str) -> None:
    for path in (cache_path(cache_dir, model),):
        try:
            path.unlink()
        except OSError:
            pass


def build(engine, root: Path, cache_dir: Path, model: str, use_cache: bool = True,
          progress: ProgressFn = None) -> Gallery:
    files = library_files(root)
    if not files:
        return Gallery()

    digest = fingerprint(root, model)
    cache = cache_path(cache_dir, model)
    if use_cache and cache.exists():
        try:
            with np.load(cache, allow_pickle=False) as data:
                if str(data["fingerprint"]) == digest:
                    names = [str(v) for v in data["names"].tolist()]
                    matrix = data["embeddings"].astype(np.float32)
                    if progress:
                        progress(100, f"命中缓存，底库 {len(names)} 条")
                    return Gallery(names, matrix)
        except (OSError, ValueError, KeyError, EOFError):
            pass

    names: List[str] = []
    features: List[np.ndarray] = []
    for index, path in enumerate(files, 1):
        if progress:
            progress(int(index * 100 / len(files)), f"建立底库 {index}/{len(files)}")
        try:
            faces = [f for f in engine.analyze(read_image(path)) if f.embedding is not None]
        except (ValueError, OSError):
            continue
        if len(faces) == 1:
            names.append(identity_of(path, root))
            features.append(faces[0].embedding)

    matrix = (np.stack(features).astype(np.float32) if features
              else np.empty((0, EMBED_DIM), np.float32))

    if use_cache and names:
        try:
            Path(cache_dir).expanduser().mkdir(parents=True, exist_ok=True)
            tmp = cache.with_name(cache.stem + ".tmp.npz")
            np.savez(tmp, fingerprint=np.array(digest),
                     names=np.array(names), embeddings=matrix)
            tmp.replace(cache)
        except OSError:
            pass

    return Gallery(names, matrix)


def detection_summary(detection: Detection) -> str:  # pragma: no cover - 调试用
    x1, y1, x2, y2 = detection.bbox
    return f"{x1:.0f},{y1:.0f},{x2:.0f},{y2:.0f} score={detection.score:.2f}"
