"""局域网开放：HTTP-JPEG 预览服务（回显到手机 / 其它电脑的浏览器）。

一个适配器同时满足两个端口语义：
- LanGatewayPort：开/关、地址、连接数、状态；
- PhoneDisplayPort：对外发布「整帧 + 标注」。

设计取舍：不做 netsh/防火墙自动提权（那是安装行为，放在 GUI 里体验很差）。
首次监听时 Windows 会弹出防火墙提示，用户允许即可；失败原因会被分类返回。
"""

from __future__ import annotations

import json
import socket
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional

import cv2

from ..core.hub import FrameHub

PREVIEW_PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>SmartGlasses 实时识别</title>
<style>
html,body{margin:0;height:100%;background:#0b0d10;color:#e8ecf1;
font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}
body{display:flex;flex-direction:column}
header{padding:10px 14px;background:#141920;border-bottom:1px solid #232b36;
display:flex;flex-wrap:wrap;gap:6px 18px;align-items:center;font-size:13px}
header b{font-weight:600;color:#9fd0ff}
.stage{flex:1;display:flex;align-items:center;justify-content:center;overflow:hidden}
img{max-width:100%;max-height:100%;object-fit:contain}
footer{padding:6px 14px;font-size:12px;color:#7c8796}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:#3ddc84;
margin-right:6px;vertical-align:middle}
</style></head><body>
<header>
  <span><span class="dot"></span>实时识别</span>
  <span>人脸库 <b id="library">-</b> 人</span>
  <span>画面人脸 <b id="faces">0</b></span>
  <span>未知截图 <b id="saved">0</b></span>
  <span>识别帧率 <b id="fps">0</b> fps</span>
</header>
<div class="stage"><img id="video" alt="实时识别画面"></div>
<footer id="source">-</footer>
<script>
const img = document.getElementById('video');
const INTERVAL = __INTERVAL__;
function refresh() {
  const next = new Image();
  next.onload = () => { img.src = next.src; };
  next.src = '/frame.jpg?t=' + Date.now();
}
setInterval(refresh, INTERVAL);
setInterval(async () => {
  try {
    const s = await (await fetch('/status.json?t=' + Date.now())).json();
    document.getElementById('library').textContent = s.library;
    document.getElementById('faces').textContent = s.faces;
    document.getElementById('saved').textContent = s.unknown_saved;
    document.getElementById('fps').textContent = Number(s.analysis_fps).toFixed(1);
    document.getElementById('source').textContent = s.source;
  } catch (e) {}
}, 1000);
refresh();
</script>
</body></html>"""


@dataclass(frozen=True)
class LanEndpoint:
    url: str
    host: str
    port: int

    def to_dict(self) -> dict:
        return {"url": self.url, "host": self.host, "port": self.port}


def pick_lan_ip() -> str:
    """取主路由网卡地址；失败回退 127.0.0.1。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"


class _Handler(BaseHTTPRequestHandler):
    server_version = "SmartGlasses/0.2"

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        gateway: "LanGateway" = self.server.gateway  # type: ignore[attr-defined]
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            interval = max(50, int(1000 / max(1.0, gateway.fps)))
            body = PREVIEW_PAGE.replace("__INTERVAL__", str(interval)).encode("utf-8")
            self._respond(body, "text/html; charset=utf-8")
        elif path == "/frame.jpg":
            jpeg = gateway.latest_jpeg()
            if jpeg is None:
                self.send_error(503, "no frame yet")
                return
            self._respond(jpeg, "image/jpeg")
        elif path == "/status.json":
            self._respond(json.dumps(gateway.stats(), ensure_ascii=False).encode("utf-8"),
                          "application/json")
        else:
            self.send_error(404)

    def _respond(self, body: bytes, content_type: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args) -> None:  # 静音
        pass


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class LanGateway:
    """线程安全的开/关 + 一份可复用的 JPEG 编码缓存。"""

    def __init__(self, hub: FrameHub) -> None:
        self._hub = hub
        self._server: Optional[_Server] = None
        self._thread: Optional[threading.Thread] = None
        self._endpoint: Optional[LanEndpoint] = None
        self._state = "closed"
        self._error = ""
        self._lock = threading.Lock()
        self._jpeg: Optional[bytes] = None
        self._jpeg_key = ("", -1)
        self._last_encode = 0.0
        self._clients = 0
        self.fps = 10.0
        self.stats_provider: Optional[Callable[[], dict]] = None

    # ------------------------------------------------------------------ 状态
    @property
    def state(self) -> str:
        return self._state

    @property
    def error(self) -> str:
        return self._error

    @property
    def endpoint(self) -> Optional[LanEndpoint]:
        return self._endpoint

    def clients(self) -> int:
        return self._clients

    # ------------------------------------------------------------------ 开关
    def open(self, port: int, bind: str = "0.0.0.0", fps: float = 10.0) -> LanEndpoint:
        with self._lock:
            if self._state == "open" and self._endpoint:
                return self._endpoint
            self._state = "opening"
            self._error = ""
            self.fps = max(1.0, float(fps))
            try:
                server = _Server((bind, int(port)), _Handler)
            except OSError as exc:
                self._state = "error"
                self._error = self._explain_bind_error(exc, int(port))
                raise RuntimeError(self._error) from exc

            server.gateway = self  # type: ignore[attr-defined]
            thread = threading.Thread(target=server.serve_forever, daemon=True,
                                      name="lan-gateway")
            thread.start()

            host = bind if bind not in ("0.0.0.0", "") else pick_lan_ip()
            self._server, self._thread = server, thread
            self._endpoint = LanEndpoint(f"http://{host}:{int(port)}/", host, int(port))
            self._state = "open"
            return self._endpoint

    def close(self) -> None:
        with self._lock:
            server, thread = self._server, self._thread
            self._server = self._thread = None
            self._endpoint = None
            self._state = "closed"
        if server is not None:
            try:
                server.shutdown()
            except Exception:
                pass
            try:
                server.server_close()
            except Exception:
                pass
        if thread is not None:
            thread.join(timeout=1.5)

    # ------------------------------------------------------------------ 出图
    def latest_jpeg(self) -> Optional[bytes]:
        # 还没有识别结果时先出原始画面，浏览器端不会看到 503；有标注后自动切换
        annotated = self._hub.annotated()
        packet = annotated if annotated is not None else self._hub.raw()
        if packet is None:
            return None
        key = ("ann" if annotated is not None else "raw", packet.seq)
        now = time.perf_counter()
        with self._lock:
            if key == self._jpeg_key and self._jpeg is not None:
                return self._jpeg
            min_interval = 1.0 / max(1.0, self.fps)
            if self._jpeg is not None and now - self._last_encode < min_interval:
                return self._jpeg
            image = packet.image
            width = image.shape[1]
            if width > 1280:
                height = round(1280 * image.shape[0] / width)
                image = cv2.resize(image, (1280, height), interpolation=cv2.INTER_AREA)
            ok, buffer = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 78])
            if not ok:
                return self._jpeg
            self._jpeg = buffer.tobytes()
            self._jpeg_key = key
            self._last_encode = now
            return self._jpeg

    def stats(self) -> dict:
        base = {"library": 0, "faces": 0, "unknown_saved": 0,
                "analysis_fps": 0.0, "source": "", "state": self._state}
        if self.stats_provider is not None:
            try:
                base.update(self.stats_provider())
            except Exception:
                pass
        return base

    # ------------------------------------------------------------------ 内部
    @staticmethod
    def _explain_bind_error(exc: OSError, port: int) -> str:
        code = getattr(exc, "winerror", None) or getattr(exc, "errno", None)
        if code in (10048, 98, 48):  # WSAEADDRINUSE / EADDRINUSE
            return f"端口 {port} 已被占用，请在设置页换一个端口"
        if code in (10013, 13, 1):  # WSAEACCES / EACCES
            return f"没有权限监听端口 {port}，请换一个大于 1024 的端口"
        return f"端口 {port} 打开失败：{exc}"
