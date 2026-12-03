"""领域实体：不依赖 Qt / OpenCV / InsightFace，任何一层都可以安全引用。"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple


class SessionState(str, Enum):
    """实时会话状态机。UI 的按钮可用性完全由它推导（见 ui/pages/live_page.py）。"""

    IDLE = "idle"
    WARMING = "warming"
    READY = "ready"
    SCANNING = "scanning"
    CONNECTING = "connecting"
    RUNNING = "running"
    PAUSED = "paused"
    ERROR = "error"

    @property
    def label(self) -> str:
        return {
            "idle": "空闲",
            "warming": "加载模型",
            "ready": "就绪",
            "scanning": "查找摄像头",
            "connecting": "连接中",
            "running": "运行中",
            "paused": "已暂停",
            "error": "出错",
        }[self.value]


@dataclass
class FramePacket:
    """一帧画面 + 序号。seq 单调递增，用于让消费者判断"有没有新帧"。"""

    seq: int
    ts: float
    image: Any  # numpy.ndarray (BGR)，放在 Any 里避免本模块强依赖 numpy
    width: int = 0
    height: int = 0

    def __post_init__(self) -> None:
        if not self.width or not self.height:
            try:
                self.height, self.width = self.image.shape[:2]
            except Exception:  # pragma: no cover - 防御性
                self.width = self.height = 0


@dataclass(frozen=True)
class Detection:
    bbox: Any  # np.ndarray，[x1, y1, x2, y2]
    score: float
    embedding: Optional[Any] = None  # np.ndarray，单位向量；None 表示人脸太小没提特征


@dataclass(frozen=True)
class Match:
    name: str
    similarity: float


@dataclass
class Annotation:
    """归一化坐标（0..1），与任何屏幕尺寸无关。"""

    bbox: Tuple[float, float, float, float]
    label: str
    state: str = "unknown"  # known | unknown | small
    similarity: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "bbox": [round(v, 5) for v in self.bbox],
            "label": self.label,
            "state": self.state,
            "similarity": round(self.similarity, 4),
        }


@dataclass
class GlassesCapabilities:
    """眼镜能力协商。空缺期全为 False，上层据此跳过渲染。"""

    present: bool = False
    width: int = 0
    height: int = 0
    color: str = "unknown"
    realtime: bool = False
    video: bool = False
    photo: bool = False
    inputs: Tuple[str, ...] = ()
    viewport: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "display": {
                "present": self.present,
                "width": self.width,
                "height": self.height,
                "color": self.color,
                "realtime": self.realtime,
            },
            "camera": {"stream": self.video, "photo": self.photo},
            "input": list(self.inputs),
            "viewport": dict(self.viewport),
        }


@dataclass
class GlassesOverlay:
    """给眼镜的叠加层：只有坐标和文字，永远不含图像字节。"""

    seq: int
    ts: float
    items: List[Annotation] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"seq": self.seq, "ts": int(self.ts * 1000), "items": [i.to_dict() for i in self.items]}


def now_ts() -> float:
    return time.time()
