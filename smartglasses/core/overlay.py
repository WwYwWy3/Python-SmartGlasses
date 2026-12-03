"""标注渲染：PIL 画中文标签（OpenCV 自带字体不支持中文）。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..domain.entities import Detection, Match

KNOWN_COLOR = (60, 200, 60)  # BGR
UNKNOWN_COLOR = (40, 40, 220)
SMALL_COLOR = (150, 150, 150)

_FONT_CANDIDATES = (
    # Windows
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyhl.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
    # macOS
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    # Linux
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def _fontconfig_font() -> Optional[str]:
    """Linux 上问 fontconfig 要一款中文字体；没有就返回 None。"""
    if not sys.platform.startswith("linux"):
        return None
    try:
        result = subprocess.run(
            ["fc-match", "-f", "%{file}", "sans-serif:lang=zh-cn"],
            capture_output=True, text=True, timeout=2)
        path = result.stdout.strip()
        return path if path and os.path.exists(path) else None
    except (OSError, subprocess.SubprocessError):
        return None


def find_font(size: int = 22) -> ImageFont.FreeTypeFont:
    """跨平台找一款能画中文的字体；全都找不到时退回 PIL 默认字体。

    优先级：resources/fonts/（项目自带）→ 系统常见路径 → fontconfig → DejaVu。
    Linux/WSL 没有中文字体时中文会显示成方框，装 fonts-noto-cjk 即可。
    """
    extra = Path(__file__).resolve().parents[2] / "resources" / "fonts"
    candidates = [str(p) for p in sorted(extra.glob("*.*"))] if extra.is_dir() else []
    candidates += [p for p in (_fontconfig_font(),) if p]
    candidates += list(_FONT_CANDIDATES)
    for path in candidates:
        if not os.path.exists(path):
            continue
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


class LabelRenderer:
    """把「文字 + 颜色」渲染成带圆角背景的小图，并按内容缓存。"""

    def __init__(self, size: int = 22) -> None:
        self._font = find_font(size)
        self._cache: Dict[Tuple[str, Tuple[int, int, int]], np.ndarray] = {}

    def patch(self, text: str, color: Tuple[int, int, int]) -> np.ndarray:
        key = (text, color)
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        left, top, right, bottom = self._font.getbbox(text)
        width, height = right - left + 16, bottom - top + 10
        canvas = Image.new("RGBA", (max(width, 1), max(height, 1)), (0, 0, 0, 0))
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle([0, 0, width - 1, height - 1], radius=4, fill=(0, 0, 0, 185))
        draw.text((8 - left, 5 - top), text, font=self._font, fill=(*reversed(color), 255))
        patch = cv2.cvtColor(np.array(canvas), cv2.COLOR_RGBA2BGRA)
        if len(self._cache) > 256:  # 防止人名动态变化时无限增长
            self._cache.clear()
        self._cache[key] = patch
        return patch

    def draw(self, frame: np.ndarray, text: str, x: int, y: int,
             color: Tuple[int, int, int]) -> None:
        patch = self.patch(text, color)
        frame_h, frame_w = frame.shape[:2]
        ph, pw = patch.shape[:2]
        if pw > frame_w or ph > frame_h:
            return
        x = max(0, min(int(x), frame_w - pw))
        y = max(0, min(int(y), frame_h - ph))
        roi = frame[y:y + ph, x:x + pw]
        alpha = patch[:, :, 3:4].astype(np.float32) / 255.0
        roi[:] = (patch[:, :, :3].astype(np.float32) * alpha
                  + roi.astype(np.float32) * (1.0 - alpha)).astype(np.uint8)


class Visualizer:
    """把检测结果画到帧上，返回新帧（不修改入参）。"""

    def __init__(self) -> None:
        self._labels = LabelRenderer()

    def annotate(self, frame: np.ndarray,
                 results: List[Tuple[Detection, Optional[Match]]]) -> np.ndarray:
        canvas = frame.copy()
        for detection, match in results:
            x1, y1, x2, y2 = np.round(detection.bbox).astype(int)
            if match is not None:
                color = KNOWN_COLOR
                label = f"{match.name} {match.similarity:.2f}"
            elif detection.embedding is not None:
                color = UNKNOWN_COLOR
                label = "未知"
            else:
                color = SMALL_COLOR
                label = "人脸过小"
            cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
            self._labels.draw(canvas, label, x1, max(0, y1 - 30), color)
        return canvas
