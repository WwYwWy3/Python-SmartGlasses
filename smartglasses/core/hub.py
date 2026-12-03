"""FrameHub：采集 / 推理 / GUI / 局域网 / 眼镜 之间的唯一共享枢纽。

设计要点（对应架构文档 5.6.3）：
- 只保存"最新一帧"，天然 latest-wins，慢消费者自动丢帧；
- 用 Condition 唤醒推理线程，避免忙等；
- 发布方永不阻塞消费者，消费者永不阻塞发布方。
"""

from __future__ import annotations

import threading
import time
from typing import Optional

from ..domain.entities import FramePacket


class FrameHub:
    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._raw: Optional[FramePacket] = None
        self._annotated: Optional[FramePacket] = None
        self._analyzed_source: Optional[FramePacket] = None
        self._raw_seq = 0
        self._ann_seq = 0
        self._closed = False

    # ------------------------------------------------------------------ 发布
    def publish_raw(self, image) -> FramePacket:
        with self._cond:
            self._raw_seq += 1
            packet = FramePacket(seq=self._raw_seq, ts=time.time(), image=image)
            self._raw = packet
            self._cond.notify_all()
            return packet

    def publish_annotated(self, image, source=None) -> FramePacket:
        with self._cond:
            self._ann_seq += 1
            packet = FramePacket(seq=self._ann_seq, ts=time.time(), image=image)
            self._annotated = packet
            if source is not None:
                self._analyzed_source = FramePacket(seq=self._ann_seq, ts=packet.ts,
                                                    image=source)
            self._cond.notify_all()
            return packet

    # ------------------------------------------------------------------ 读取
    def raw(self) -> Optional[FramePacket]:
        with self._cond:
            return self._raw

    def annotated(self) -> Optional[FramePacket]:
        with self._cond:
            return self._annotated

    def analyzed_source(self) -> Optional[FramePacket]:
        """产生当前标注帧的那一张原始帧（同步模式用来对齐左右窗口）。"""
        with self._cond:
            return self._analyzed_source

    def wait_raw(self, after_seq: int, timeout: float = 0.2) -> Optional[FramePacket]:
        """等到出现比 after_seq 新的帧；超时返回 None。"""
        deadline = time.monotonic() + timeout
        with self._cond:
            while not self._closed:
                if self._raw is not None and self._raw.seq > after_seq:
                    return self._raw
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(remaining)
            return None

    def wait_annotated(self, after_seq: int, timeout: float = 0.2) -> Optional[FramePacket]:
        deadline = time.monotonic() + timeout
        with self._cond:
            while not self._closed:
                if self._annotated is not None and self._annotated.seq > after_seq:
                    return self._annotated
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(remaining)
            return None

    # ------------------------------------------------------------------ 生命周期
    def clear(self) -> None:
        with self._cond:
            self._raw = None
            self._annotated = None
            self._analyzed_source = None
            self._cond.notify_all()

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    @property
    def closed(self) -> bool:
        with self._cond:
            return self._closed
