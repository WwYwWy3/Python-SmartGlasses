"""摄像头：DroidCam 自动发现、USB、网络流、视频文件，统一成一个被动式 FrameSource。

与旧实现的区别：FrameSource 不再自带线程，只提供 open() / read() / close()，
线程由 LiveSession 的 CaptureWorker 持有——这样"暂停/停止"只有一个地方管。
"""

from __future__ import annotations

import math
import socket
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, List, Optional

import cv2
import numpy as np

DROIDCAM_PORT = 4747
STREAM_PREFIXES = ("http://", "https://", "rtsp://", "rtmp://")

ProgressFn = Optional[Callable[[int, str], None]]


@dataclass(frozen=True)
class SourceSpec:
    kind: str
    value: str
    scan_timeout: float = 0.25
    capture_width: int = 0


def _local_ipv4() -> List[str]:
    """尽量收集本机 IPv4（主路由网段优先）。"""
    ips: List[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            ips.append(sock.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.append(info[4][0])
    except OSError:
        pass
    seen, result = set(), []
    for ip in ips:
        if ip.startswith(("127.", "169.254.")) or ip in seen:
            continue
        seen.add(ip)
        result.append(ip)
    return result


def _prefixes() -> List[str]:
    return sorted({".".join(ip.split(".")[:3]) for ip in _local_ipv4()})


def discover_droidcam(timeout: float = 0.25,
                      cancel: Optional[threading.Event] = None,
                      progress: ProgressFn = None) -> List[str]:
    """扫描本机所在 /24 网段的 4747 端口，返回可用的 MJPEG 地址。"""
    prefixes = _prefixes()
    if not prefixes:
        raise RuntimeError("未找到可用的局域网网段，请确认已连接 Wi-Fi")

    hosts = [f"{prefix}.{index}" for prefix in prefixes for index in range(1, 255)]
    total = len(hosts)
    done = 0
    lock = threading.Lock()

    def probe(host: str) -> Optional[str]:
        nonlocal done
        if cancel is not None and cancel.is_set():
            return None
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(timeout)
                found = host if sock.connect_ex((host, DROIDCAM_PORT)) == 0 else None
        except OSError:
            found = None
        with lock:
            done += 1
            if progress and done % 16 == 0:
                progress(int(done * 100 / total), f"正在查找 DroidCam {done}/{total}")
        return found

    with ThreadPoolExecutor(max_workers=96) as pool:
        found = [host for host in pool.map(probe, hosts) if host]

    if not found:
        raise RuntimeError(
            "未发现 DroidCam。请确认：手机与电脑同一 Wi-Fi、DroidCam 已启动、"
            "没有被其它客户端占用；也可以改用「网络流地址」手动填 http://手机IP:4747/video"
        )
    return [f"http://{host}:{DROIDCAM_PORT}/video" for host in found]


class FrameSource:
    def __init__(self, spec: SourceSpec) -> None:
        self._spec = spec
        self._cap: Optional[cv2.VideoCapture] = None
        self._target: Optional[str] = None
        self._misses = 0
        self._candidates: List[str] = []
        self._last_open_attempt = 0.0
        self._eof = False
        self._frame_interval = 0.0
        self._next_frame_time = 0.0
        self.width = 0
        self.height = 0
        self.fps = 30.0

    # ------------------------------------------------------------------ 打开
    @property
    def name(self) -> str:
        return self._target or self._spec.value or self._spec.kind

    def open(self, progress: ProgressFn = None,
             cancel: Optional[threading.Event] = None) -> None:
        kind = self._spec.kind
        if kind == "droidcam":
            if progress:
                progress(0, "正在查找 DroidCam…")
            urls = discover_droidcam(self._spec.scan_timeout, cancel, progress)
            self._candidates = urls
        elif kind == "usb":
            self._candidates = [self._spec.value.strip() or "0"]
        elif kind == "url":
            url = self._spec.value.strip()
            if not url:
                raise RuntimeError("网络流地址为空")
            self._candidates = [url]
        elif kind == "file":
            self._candidates = [self._spec.value.strip()]
        else:
            raise RuntimeError(f"未知的视频源类型：{kind}")

        self._open_first_available()

    def _open_first_available(self) -> None:
        for candidate in self._candidates:
            if candidate.isdigit():
                target: object = int(candidate)
            else:
                target = candidate
            cap = cv2.VideoCapture(target)
            if cap.isOpened():
                self._cap = cap
                self._target = str(candidate)
                break
            cap.release()
        if self._cap is None:
            self._explain_failure()
            raise RuntimeError(f"无法打开视频源：{self._candidates}")

        fps = self._cap.get(cv2.CAP_PROP_FPS)
        self.fps = fps if math.isfinite(fps) and 0 < fps < 240 else 30.0
        # 视频文件按原始帧率播放，否则 40 帧会在一瞬间读完
        self._frame_interval = 1.0 / self.fps if self._spec.kind == "file" else 0.0
        self._next_frame_time = time.perf_counter()
        self.width = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

        # 预读一帧，确认真的能出画面（有些源 isOpened 为 True 但读不出来）
        ok, frame = self._cap.read()
        if not ok or frame is None:
            self._cap.release()
            self._cap = None
            raise RuntimeError("视频源已打开但读不到画面，请检查摄像头是否被占用")
        self._first_frame = frame

    def _explain_failure(self) -> None:
        for candidate in self._candidates:
            if not candidate.lower().startswith(("http://", "https://")):
                continue
            try:
                with urllib.request.urlopen(candidate, timeout=3) as response:
                    head = (response.read(8192)
                            if response.headers.get_content_type() == "text/html" else b"")
            except (urllib.error.URLError, OSError, ValueError):
                continue
            if b"DroidCam is Busy" in head:
                raise RuntimeError(
                    "DroidCam 正被其它客户端占用：请关闭电脑/平板上的 DroidCam 客户端或虚拟摄像头后重试"
                )

    # ------------------------------------------------------------------ 读取
    def read(self) -> Optional[np.ndarray]:
        """读一帧；断流时内部尝试重连，连续失败返回 None。"""
        if self._eof:
            return None
        if self._cap is None:
            now = time.monotonic()
            if now - self._last_open_attempt < 1.0:
                return None
            self._last_open_attempt = now
            try:
                self._open_first_available()
            except RuntimeError:
                return None

        first = getattr(self, "_first_frame", None)
        if first is not None:
            self._first_frame = None
            self._pace()
            return self._postprocess(first)

        ok, frame = self._cap.read()
        if ok and frame is not None:
            self._misses = 0
            self._pace()
            return self._postprocess(frame)

        self._misses += 1
        if self._misses >= 5:
            self._misses = 0
            self._cap.release()
            self._cap = None
            if self._spec.kind == "file":
                self._eof = True  # 视频文件播放完就结束，不循环
        return None

    def _pace(self) -> None:
        """视频文件按原始帧率节流；实时源不节流（read 本身就是阻塞的）。"""
        if self._frame_interval <= 0:
            return
        now = time.perf_counter()
        if self._next_frame_time > now:
            time.sleep(self._next_frame_time - now)
        self._next_frame_time = max(self._next_frame_time, now) + self._frame_interval

    def _postprocess(self, frame: np.ndarray) -> np.ndarray:
        width = self._spec.capture_width
        if width and frame.shape[1] > width:
            height = round(width * frame.shape[0] / frame.shape[1])
            frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
        return frame

    # ------------------------------------------------------------------ 关闭
    @property
    def finished(self) -> bool:
        return self._eof

    def close(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
            self._cap = None
