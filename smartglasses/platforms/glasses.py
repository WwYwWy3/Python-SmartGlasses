"""眼镜接口：本阶段「空缺但已定型」。

- 接口定义好（能力协商 / 连接 / 取流 / 渲染叠加 / 输入）
- 提供空实现与 Mock 实现，保证没有眼镜时全链路照常跑
- 真正的厂商适配（CXR-M / 眼镜端 APK 中继）留空，见架构文档 5.3 接口 3
"""

from __future__ import annotations

import threading
from typing import Callable, List, Optional, Protocol, runtime_checkable

from ..domain.entities import Annotation, GlassesCapabilities, GlassesOverlay

InputCallback = Callable[[str], None]
OverlayCallback = Callable[[GlassesOverlay], None]


@runtime_checkable
class GlassesPort(Protocol):
    def capabilities(self) -> GlassesCapabilities: ...
    def connect(self) -> bool: ...
    def render(self, overlay: GlassesOverlay) -> None: ...
    def set_input_listener(self, callback: Optional[InputCallback]) -> None: ...
    def close(self) -> None: ...


class NullGlassesAdapter:
    """空适配器：什么都不做，但绝不抛异常。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._callback: Optional[InputCallback] = None
        self.render_calls = 0

    def capabilities(self) -> GlassesCapabilities:
        return GlassesCapabilities(present=False)

    def connect(self) -> bool:
        return False

    def render(self, overlay: GlassesOverlay) -> None:
        with self._lock:
            self.render_calls += 1

    def set_input_listener(self, callback: Optional[InputCallback]) -> None:
        self._callback = callback

    def close(self) -> None:
        return


class MockGlassesAdapter:
    """把叠加层回调给一个渲染函数，用于没有硬件时联调。"""

    def __init__(self, on_overlay: Optional[OverlayCallback] = None) -> None:
        self._on_overlay = on_overlay
        self._connected = False
        self._input: Optional[InputCallback] = None
        self.last: Optional[GlassesOverlay] = None

    def capabilities(self) -> GlassesCapabilities:
        return GlassesCapabilities(
            present=True, width=480, height=640, color="mono_green",
            realtime=True, video=True, photo=True,
            inputs=("tap", "swipe_fwd", "swipe_back", "double_tap", "touch_marker"),
            viewport={"cropW": 0.28, "cropH": 0.28, "offsetX": 0.36, "offsetY": 0.36},
        )

    def connect(self) -> bool:
        self._connected = True
        return True

    def render(self, overlay: GlassesOverlay) -> None:
        self.last = overlay
        if self._on_overlay is not None:
            self._on_overlay(overlay)

    def set_input_listener(self, callback: Optional[InputCallback]) -> None:
        self._input = callback

    def close(self) -> None:
        self._connected = False


def build_overlay(seq: int, ts: float, annotations: List[Annotation]) -> GlassesOverlay:
    """把归一化标注转成眼镜叠加层（只保留前 3 条，镜片放不下更多）。"""
    items = [a for a in annotations if a.state != "small"][:3]
    return GlassesOverlay(seq=seq, ts=ts, items=items)
