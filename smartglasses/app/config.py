"""配置：单一数据源。

- ``Settings``：运行时对象（扁平字段，便于代码访问）
- ``PARAMS``：参数元数据（分组、标签、类型、范围、生效方式）
  → 同时驱动「设置页 UI」「config.json 读写」「默认值」「校验」
- ``SettingsStore``：原子读写 JSON，坏文件回退默认值

三者共用一份 PARAMS，避免"界面加了个参数、JSON 没加"这种经典漂移。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

APP_NAME = "SmartGlasses"
CONFIG_VERSION = 1

# 生效方式
APPLY_LIVE = "live"  # 立刻生效
APPLY_SESSION = "session"  # 下次「开始检测」生效
APPLY_APP = "app"  # 需要重启程序


def app_root() -> Path:
    """项目根目录（Python-SmartGlasses/）。"""
    return Path(__file__).resolve().parents[2]


def resolve_path(value: str) -> Path:
    """相对路径一律相对项目根目录，绝对路径原样展开 ~。"""
    path = Path(os.path.expanduser(str(value).strip()))
    return path if path.is_absolute() else (app_root() / path)


def default_config_path() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return base / APP_NAME / "config.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME / "config.json"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "smartglasses" / "config.json"


@dataclass(frozen=True)
class Param:
    section: str  # config.json 里的分组名
    section_label: str  # 设置页里的分组标题
    key: str  # config.json 里的键
    attr: str  # Settings 上的字段
    label: str  # 控件标签
    kind: str  # choice | text | int | float | bool | path
    default: Any
    choices: Tuple[Tuple[str, str], ...] = ()  # (值, 显示名)
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    step: float = 1.0
    decimals: int = 2
    apply: str = APPLY_LIVE
    help: str = ""


PARAMS: Tuple[Param, ...] = (
    # ------------------------------------------------------------------ 采集
    Param("camera", "采集", "source_type", "source_type", "视频源类型", "choice", "droidcam",
          choices=(("droidcam", "DroidCam（自动发现）"),
                   ("url", "网络流地址（手动）"),
                   ("usb", "USB 摄像头（索引）"),
                   ("file", "视频文件")),
          apply=APPLY_SESSION, help="DroidCam 手机端需与电脑在同一 Wi-Fi"),
    Param("camera", "采集", "source_value", "source_value", "地址 / 索引 / 路径", "text", "",
          apply=APPLY_SESSION, help="url: http://IP:4747/video ；usb: 0 ；file: 视频路径"),
    Param("camera", "采集", "scan_timeout", "scan_timeout", "发现超时（秒）", "float", 0.25,
          minimum=0.05, maximum=3.0, step=0.05, decimals=2, apply=APPLY_SESSION),
    Param("camera", "采集", "capture_width", "capture_width", "采集降采样宽度", "int", 0,
          minimum=0, maximum=4096, step=80, apply=APPLY_SESSION,
          help="0 = 保持原始宽度；建议 960，可显著降低 GUI/推理开销"),

    # ------------------------------------------------------------------ 推理
    Param("inference", "推理", "model", "model", "模型包", "choice", "buffalo_l",
          choices=(("buffalo_l", "buffalo_l"), ("buffalo_s", "buffalo_s")),
          apply=APPLY_SESSION),
    Param("inference", "推理", "model_root", "model_root", "模型缓存目录", "path", "~/.insightface",
          apply=APPLY_SESSION),
    Param("inference", "推理", "det_size", "det_size", "检测输入边长", "choice", 320,
          choices=((160, "160"), (256, "256"), (320, "320"), (480, "480"), (640, "640")),
          apply=APPLY_SESSION, help="32 的倍数；越大越准越慢"),
    Param("inference", "推理", "det_thresh", "det_thresh", "检测阈值", "float", 0.5,
          minimum=0.05, maximum=0.99, step=0.01, decimals=2),
    Param("inference", "推理", "min_face", "min_face", "最小人脸边长（px）", "int", 40,
          minimum=8, maximum=512, step=4),
    Param("inference", "推理", "threads", "threads", "推理线程数", "int", 4,
          minimum=1, maximum=64, step=1, apply=APPLY_SESSION),
    Param("inference", "推理", "analysis_fps", "analysis_fps", "识别帧率（fps）", "float", 3.0,
          minimum=0.2, maximum=30.0, step=0.5, decimals=1),

    # ------------------------------------------------------------------ 识别
    Param("recognition", "识别", "match_thresh", "match_thresh", "相似度阈值", "float", 0.35,
          minimum=0.0, maximum=1.0, step=0.01, decimals=2, help="越大越严格"),
    Param("recognition", "识别", "match_margin", "match_margin", "与第二名的间隔", "float", 0.10,
          minimum=0.0, maximum=1.0, step=0.01, decimals=2),

    # ------------------------------------------------------------------ 回显
    Param("display", "回显", "preview_width", "preview_width", "预览宽度（px）", "int", 960,
          minimum=320, maximum=3840, step=64),
    Param("display", "回显", "ui_fps", "ui_fps", "界面刷新率（fps）", "int", 30,
          minimum=5, maximum=60, step=1),
    Param("display", "回显", "sync_views", "sync_views", "左右双窗同步", "bool", False,
          help="开启后左窗跟随右窗（看同一时刻），适合截图演示"),

    # ------------------------------------------------------------------ 局域网
    Param("lan", "局域网", "enabled", "lan_enabled", "允许局域网访问", "bool", False,
          help="开关会出现在实时页右上角，这里只是默认值"),
    Param("lan", "局域网", "fps", "lan_fps", "局域网刷新率（fps）", "float", 10.0,
          minimum=1.0, maximum=30.0, step=1.0, decimals=1),
    Param("lan", "局域网", "port", "lan_port", "端口", "int", 8090,
          minimum=1024, maximum=65535, step=1),
    Param("lan", "局域网", "bind", "lan_bind", "绑定地址", "choice", "0.0.0.0",
          choices=(("0.0.0.0", "全部网卡 0.0.0.0"), ("127.0.0.1", "仅本机 127.0.0.1")),
          apply=APPLY_SESSION),

    # ------------------------------------------------------------------ 未知人脸
    Param("unknown", "未知人脸", "enabled", "unknown_enabled", "保存未知人脸", "bool", True,
          help="按固定间隔采样并去重；涉及生物特征，公开场合请谨慎"),
    Param("unknown", "未知人脸", "dir", "unknown_dir", "保存目录", "path", "unknown_faces",
          apply=APPLY_SESSION),
    Param("unknown", "未知人脸", "interval", "unknown_interval", "采样间隔（秒）", "float", 3.0,
          minimum=0.2, maximum=600.0, step=0.5, decimals=1),
    Param("unknown", "未知人脸", "dedupe", "unknown_dedupe", "去重相似度", "float", 0.45,
          minimum=0.0, maximum=1.0, step=0.05, decimals=2, help="0 表示关闭去重"),

    # ------------------------------------------------------------------ 存储
    Param("storage", "存储", "library", "library", "人脸库目录", "path", "faces",
          apply=APPLY_SESSION, help="每个人一个子目录，或直接用文件名作为身份"),
    Param("storage", "存储", "cache_dir", "cache_dir", "缓存目录", "path", "~/.cache/smartglasses",
          apply=APPLY_SESSION),
    Param("storage", "存储", "use_cache", "use_cache", "使用特征缓存", "bool", True,
          apply=APPLY_SESSION),
)

SECTIONS: Tuple[Tuple[str, str], ...] = (
    ("camera", "采集"),
    ("inference", "推理"),
    ("recognition", "识别"),
    ("display", "回显"),
    ("lan", "局域网"),
    ("unknown", "未知人脸"),
    ("storage", "存储"),
)


def _coerce(kind: str, value: Any, default: Any) -> Any:
    """把 JSON 里的值收敛到目标类型；坏值回退默认值。"""
    try:
        if kind == "bool":
            if isinstance(value, str):
                return value.strip().lower() in ("1", "true", "yes", "on")
            return bool(value)
        if kind == "int":
            return int(float(value))
        if kind == "float":
            return float(value)
        if kind == "choice":
            return type(default)(value) if isinstance(default, (int, float)) else str(value)
        return str(value)
    except (TypeError, ValueError):
        return default


@dataclass
class Settings:
    # 采集
    source_type: str = "droidcam"
    source_value: str = ""
    scan_timeout: float = 0.25
    capture_width: int = 0
    # 推理
    model: str = "buffalo_l"
    model_root: str = "~/.insightface"
    det_size: int = 320
    det_thresh: float = 0.5
    min_face: int = 40
    threads: int = 4
    analysis_fps: float = 3.0
    # 识别
    match_thresh: float = 0.35
    match_margin: float = 0.10
    # 回显
    preview_width: int = 960
    ui_fps: int = 30
    sync_views: bool = False
    # 局域网
    lan_enabled: bool = False
    lan_fps: float = 10.0
    lan_port: int = 8090
    lan_bind: str = "0.0.0.0"
    # 未知人脸
    unknown_enabled: bool = True
    unknown_dir: str = "unknown_faces"
    unknown_interval: float = 3.0
    unknown_dedupe: float = 0.45
    # 存储
    library: str = "faces"
    cache_dir: str = "~/.cache/smartglasses"
    use_cache: bool = True

    # ------------------------------------------------------------- 校验 / 转换
    def validate(self) -> "Settings":
        label = {p.attr: p.label for p in PARAMS}
        errors: List[str] = []
        if self.source_type not in ("droidcam", "url", "usb", "file"):
            errors.append(f"{label['source_type']}不合法")
        if self.source_type == "url" and not self.source_value.strip():
            errors.append(f"{label['source_type']}为网络流时，{label['source_value']}不能为空")
        if self.det_size < 32 or self.det_size % 32:
            errors.append(f"{label['det_size']}必须是 32 的正整数倍")
        for name in ("det_thresh", "match_thresh", "match_margin", "unknown_dedupe"):
            value = getattr(self, name)
            if not 0.0 <= float(value) <= 1.0:
                errors.append(f"{label[name]}必须位于 0 到 1 之间")
        if self.min_face < 1 or self.threads < 1:
            errors.append(f"{label['min_face']}与{label['threads']}必须为正整数")
        if not 0.2 <= float(self.analysis_fps) <= 30:
            errors.append(f"{label['analysis_fps']}必须位于 0.2 到 30 之间")
        if not 1 <= int(self.ui_fps) <= 60:
            errors.append(f"{label['ui_fps']}必须位于 1 到 60 之间")
        if not 1.0 <= float(self.lan_fps) <= 30:
            errors.append(f"{label['lan_fps']}必须位于 1 到 30 之间")
        if not 1 <= int(self.lan_port) <= 65535:
            errors.append(f"{label['lan_port']}必须位于 1 到 65535 之间")
        if not str(self.lan_bind).strip():
            errors.append(f"{label['lan_bind']}不能为空")
        if not str(self.library).strip():
            errors.append(f"{label['library']}不能为空")
        if self.unknown_interval <= 0:
            errors.append(f"{label['unknown_interval']}必须为正数")
        if errors:
            raise ValueError("；".join(errors))
        return self

    def to_dict(self) -> Dict[str, Any]:
        data: Dict[str, Any] = {"version": CONFIG_VERSION}
        for section, _ in SECTIONS:
            data[section] = {}
        for param in PARAMS:
            data[param.section][param.key] = getattr(self, param.attr)
        return data

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "Settings":
        """宽容读取：缺字段用默认值，坏类型回退默认值，允许多余字段。"""
        data = data or {}
        settings = cls()
        for param in PARAMS:
            raw = (data.get(param.section) or {}).get(param.key, param.default)
            setattr(settings, param.attr, _coerce(param.kind, raw, param.default))
        return settings

    def copy(self) -> "Settings":
        return replace(self)

    def changed_fields(self, other: "Settings") -> List[Param]:
        return [p for p in PARAMS if getattr(self, p.attr) != getattr(other, p.attr)]

    def requires_restart(self, other: "Settings") -> bool:
        return any(p.apply == APPLY_APP for p in self.changed_fields(other))


class SettingsStore:
    """config.json 的读写。原子写：临时文件 + os.replace。"""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path else default_config_path()

    def exists(self) -> bool:
        return self.path.exists()

    def load(self) -> Tuple[Settings, List[str]]:
        warnings: List[str] = []
        if not self.path.exists():
            return Settings(), warnings
        try:
            # utf-8-sig：兼容 Windows 记事本 / PowerShell 写入的 BOM
            data = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            warnings.append(f"配置文件读取失败，已使用默认值：{exc}")
            return Settings(), warnings
        if not isinstance(data, dict):
            warnings.append("配置文件格式不正确，已使用默认值")
            return Settings(), warnings
        version = data.get("version", 0)
        if version and version > CONFIG_VERSION:
            warnings.append(f"配置文件版本 {version} 高于程序支持的 {CONFIG_VERSION}，未知字段将被忽略")
        settings = Settings.from_dict(data)
        try:
            settings.validate()
        except ValueError as exc:
            warnings.append(f"配置校验未通过，部分值可能被裁剪：{exc}")
        return settings, warnings

    def save(self, settings: Settings) -> Path:
        settings.validate()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(settings.to_dict(), ensure_ascii=False, indent=2)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".config-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        return self.path

    def write_default(self, path: Optional[Path] = None) -> Path:
        target = Path(path) if path else app_root() / "config.example.json"
        target.write_text(
            json.dumps(Settings().to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return target
