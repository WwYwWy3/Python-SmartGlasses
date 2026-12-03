"""人脸录入：校验 → 提特征 → 落盘 → 增量入库 → 失效缓存。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np

from ..core.gallery import Gallery, Person, identity_of, invalidate_cache, library_files, read_image

_BAD_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


@dataclass
class Validation:
    ok: bool
    message: str
    face_count: int = 0
    bbox: Optional[np.ndarray] = None
    sharpness: float = 0.0
    embedding: Optional[np.ndarray] = None


def _sharpness(image: np.ndarray, bbox: np.ndarray) -> float:
    x1, y1, x2, y2 = [int(v) for v in bbox]
    crop = image[max(0, y1):max(0, y2), max(0, x1):max(0, x2)]
    if crop.size == 0:
        return 0.0
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


class EnrollService:
    def __init__(self, engine, gallery: Gallery, library_root: Path,
                 cache_dir: Path, model: str) -> None:
        self._engine = engine
        self._gallery = gallery
        self._root = Path(library_root)
        self._cache_dir = Path(cache_dir)
        self._model = model

    # ------------------------------------------------------------------ 查询
    def people(self) -> List[Person]:
        return self._gallery.people()

    def thumbnail(self, name: str) -> Optional[Path]:
        for path in library_files(self._root):
            if identity_of(path, self._root) == name:
                return path
        return None

    # ------------------------------------------------------------------ 校验
    def validate(self, image: np.ndarray, min_face: int = 40) -> Validation:
        if image is None or image.size == 0:
            return Validation(False, "没有可用的图片")
        try:
            faces = self._engine.analyze(image)
        except Exception as exc:  # noqa: BLE001
            return Validation(False, f"检测失败：{exc}")
        if not faces:
            return Validation(False, "未检测到人脸，请换一张正脸照片")
        if len(faces) > 1:
            return Validation(False, f"检测到 {len(faces)} 张脸，请只保留一个人")
        face = faces[0]
        x1, y1, x2, y2 = face.bbox
        side = float(min(x2 - x1, y2 - y1))
        sharp = _sharpness(image, face.bbox)
        if side < min_face:
            return Validation(False, f"人脸太小（{side:.0f}px，要求 ≥ {min_face}px）",
                              1, face.bbox, sharp, face.embedding)
        if face.embedding is None:
            return Validation(False, "无法提取人脸特征，请换一张更清晰的正脸", 1, face.bbox, sharp)
        if sharp < 25:
            return Validation(True, f"偏模糊（清晰度 {sharp:.0f}），建议换一张更清楚的照片",
                              1, face.bbox, sharp, face.embedding)
        return Validation(True, f"检测到 1 张人脸 · {side:.0f}px · 清晰度 {sharp:.0f}",
                          1, face.bbox, sharp, face.embedding)

    # ------------------------------------------------------------------ 写入
    def add(self, name: str, image: np.ndarray, allow_existing: bool = False,
            overwrite: bool = False) -> Tuple[str, Path]:
        clean = _BAD_NAME.sub("_", name.strip())
        if not clean:
            raise ValueError("姓名不能为空")
        exists = any(p.name == clean for p in self.people())
        if exists and not allow_existing:
            raise ValueError(f"「{clean}」已存在")
        if exists and overwrite:
            self.remove(clean)
        validation = self.validate(image)
        if not validation.ok or validation.embedding is None:
            raise ValueError(validation.message)

        person_dir = self._root / clean
        person_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        target = person_dir / f"{stamp}.jpg"
        ok, buffer = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 94])
        if not ok:
            raise ValueError("图片编码失败")
        target.write_bytes(buffer.tobytes())

        self._gallery.add(clean, validation.embedding)
        invalidate_cache(self._cache_dir, self._model)
        return clean, target

    def remove(self, name: str) -> int:
        clean = _BAD_NAME.sub("_", name.strip())
        person_dir = self._root / clean
        if person_dir.is_dir():
            for path in sorted(person_dir.glob("*"), reverse=True):
                try:
                    path.unlink()
                except OSError:
                    pass
            try:
                person_dir.rmdir()
            except OSError:
                pass
        else:
            for path in library_files(self._root):
                if path.stem == clean:
                    try:
                        path.unlink()
                    except OSError:
                        pass
        removed = self._gallery.remove(clean)
        invalidate_cache(self._cache_dir, self._model)
        return removed

    def reload(self, engine) -> Gallery:
        """把磁盘重新读一遍（外部改了目录时用）。"""
        from ..core.gallery import build
        self._engine = engine
        return build(engine, self._root, self._cache_dir, self._model, use_cache=False)


def load_preview(path: Path) -> Optional[np.ndarray]:
    try:
        return read_image(path)
    except (ValueError, OSError):
        return None
