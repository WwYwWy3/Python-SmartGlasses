"""环境自检：`python run.py --doctor`。

解决一类最常见的困惑："pip list 里明明有，程序却说没装"。
通常是下面三种情况之一：
1. `pip` 和 `python` 不是同一个解释器（conda 多环境、Windows 多 Python）；
2. 装在 WSL 里，却在 Windows 上跑（或反过来）；
3. 包装上了但 import 失败（DLL 缺失 / Python 版本过高 / 架构不匹配）。
"""

from __future__ import annotations

import importlib
import json
import os
import platform
import shutil
import site
import subprocess
import sys
from dataclasses import dataclass
from typing import List, Optional, Tuple

# (import 名, pip 包名, 用途)
DEPENDENCIES: Tuple[Tuple[str, str, str], ...] = (
    ("PyQt5", "PyQt5", "图形界面"),
    ("cv2", "opencv-python", "图像读写/缩放"),
    ("numpy", "numpy", "数值计算"),
    ("PIL", "Pillow", "中文标签渲染"),
    ("onnxruntime", "onnxruntime", "模型推理"),
    ("insightface", "insightface", "人脸检测/特征"),
)

OPTIONAL: Tuple[Tuple[str, str, str], ...] = (
    ("qrcode", "qrcode[pil]", "局域网二维码（可选）"),
)


@dataclass
class Check:
    module: str
    package: str
    purpose: str
    ok: bool
    version: str = ""
    error: str = ""
    optional: bool = False


def _version(module: str, mod) -> str:
    try:
        if module == "PyQt5":
            from PyQt5 import QtCore
            return f"Qt {QtCore.QT_VERSION_STR}"
        if module == "cv2":
            return str(mod.__version__)
        return str(getattr(mod, "__version__", "") or "")
    except Exception:  # noqa: BLE001
        return ""


def check(module: str, package: str, purpose: str, optional: bool = False) -> Check:
    try:
        mod = importlib.import_module(module)
    except Exception as exc:  # noqa: BLE001 - 要的就是把真实原因打印出来
        return Check(module, package, purpose, False,
                     error=f"{type(exc).__name__}: {exc}", optional=optional)
    return Check(module, package, purpose, True,
                 version=_version(module, mod), optional=optional)


def run_all() -> List[Check]:
    results = [check(*item) for item in DEPENDENCIES]
    results += [check(*item, optional=True) for item in OPTIONAL]
    return results


def _pip_info() -> str:
    try:
        out = subprocess.run([sys.executable, "-m", "pip", "-V"],
                             capture_output=True, text=True, timeout=15)
        return (out.stdout or out.stderr).strip()
    except Exception as exc:  # noqa: BLE001
        return f"(无法执行 pip：{exc})"


def _pip_command() -> str:
    """检查 `pip` 这个命令本身指向哪里（常见坑：激活了 conda 但 pip 还是别人的）。"""
    path = shutil.which("pip")
    if not path:
        return "未找到 pip 命令（请用 python -m pip）"
    expected = os.path.join(os.path.dirname(sys.executable),
                            "pip.exe" if os.name == "nt" else "pip")
    if os.path.exists(expected) and os.path.realpath(path) == os.path.realpath(expected):
        return path
    return f"{path}  ⚠ 不是当前解释器的 pip，请改用「python -m pip」"


def _conda_info() -> str:
    """优先读环境变量；直接调用 env/bin/python 时也能从 sys.prefix 推断。"""
    prefix = os.environ.get("CONDA_PREFIX", "")
    name = os.environ.get("CONDA_DEFAULT_ENV", "")
    if not prefix and os.path.isdir(os.path.join(sys.prefix, "conda-meta")):
        prefix = sys.prefix
        name = os.path.basename(sys.prefix)
    if not prefix:
        return f"未使用 conda（sys.prefix={sys.prefix}）"
    mismatch = "" if os.path.realpath(prefix) == os.path.realpath(sys.prefix) else "  ⚠ 与当前解释器不一致"
    return f"{name or '(base)'} → {prefix}{mismatch}"


def _site_packages() -> str:
    try:
        paths = site.getsitepackages()
    except AttributeError:  # 某些虚拟环境
        paths = [p for p in sys.path if p.endswith("site-packages")][:1]
    return paths[0] if paths else "(未知)"


def explain_import_error(exc: BaseException) -> str:
    """把 import 失败翻译成人话。"""
    text = f"{type(exc).__name__}: {exc}"
    lines = [
        f"[error] 无法加载 PyQt5（{text}）",
        f"        当前解释器：{sys.executable}",
        f"        Python 版本：{platform.python_version()}",
        "",
    ]
    if isinstance(exc, ModuleNotFoundError):
        lines += [
            "  看起来这个解释器里没有 PyQt5。最常见的两个原因：",
            "    1) 装依赖和跑程序不是同一个 Python：用同一个解释器安装",
            f"       \"{sys.executable}\" -m pip install PyQt5",
            "    2) 环境没激活：先 conda activate <环境名>，再确认 python -c \"import sys;print(sys.executable)\"",
        ]
    elif "DLL load failed" in text or "dll" in text.lower():
        lines += [
            "  PyQt5 装了，但加载 DLL 失败。按顺序排查：",
            "    1) 装 Microsoft VC++ 运行库（vc_redist.x64.exe）；",
            "    2) Python 版本过高：PyQt5 对 3.13+ 支持滞后，建议用 3.10–3.12；",
            "    3) 重装：python -m pip install --force-reinstall PyQt5 PyQt5-Qt5 PyQt5-sip；",
            "    4) 与 opencv-python 的 Qt 插件冲突：先卸载 opencv-python，改装 opencv-python-headless。",
        ]
    else:
        lines += [
            "  PyQt5 装了，但 import 抛了异常，按上面的错误信息排查；",
            "  也可以换一个干净环境：conda create -n sg python=3.11 -y && pip install -r requirements.txt",
        ]
    lines += ["", "  更完整的检查：python run.py --doctor"]
    return "\n".join(lines)


_PROBE = (
    "import sys, json\n"
    "r = {'version': sys.version.split()[0]}\n"
    "for m in ('PyQt5', 'cv2', 'insightface'):\n"
    "    try:\n"
    "        __import__(m)\n"
    "        r[m] = True\n"
    "    except Exception:\n"
    "        r[m] = False\n"
    "print(json.dumps(r))\n"
)


def _probe_interpreter(path: str) -> Optional[dict]:
    try:
        out = subprocess.run([path, "-c", _PROBE], capture_output=True,
                             text=True, timeout=25)
        if out.returncode != 0:
            return None
        return json.loads(out.stdout.strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        return None


def scan_other_interpreters() -> List[Tuple[str, dict]]:
    """看看 PATH 上还有哪些 Python，以及它们的依赖情况。"""
    candidates: List[str] = []
    for name in ("python3", "python"):
        path = shutil.which(name)
        if path:
            candidates.append(path)
    seen = {os.path.realpath(sys.executable)}
    results: List[Tuple[str, dict]] = []
    for path in candidates:
        real = os.path.realpath(path)
        if real in seen:
            continue
        seen.add(real)
        info = _probe_interpreter(path)
        if info:
            results.append((path, info))
    return results


def doctor() -> int:
    print("=" * 64)
    print("SmartGlasses 环境自检")
    print("=" * 64)
    print(f"解释器      : {sys.executable}")
    print(f"Python      : {platform.python_version()} ({platform.python_implementation()})")
    print(f"平台        : {platform.platform()}")
    print(f"WSL         : {'是' if 'microsoft' in platform.release().lower() else '否'}")
    print(f"conda 环境  : {_conda_info()}")
    print(f"site-packages: {_site_packages()}")
    print(f"pip (模块)  : {_pip_info()}")
    print(f"pip (命令)  : {_pip_command()}")
    print(f"工作目录    : {os.getcwd()}")
    if sys.version_info >= (3, 13):
        print("⚠ Python 3.13+ 上 PyQt5 可能无法导入，建议 3.10–3.12")
    print("-" * 64)

    checks = run_all()
    failed_core = []
    for item in checks:
        flag = "OK  " if item.ok else ("可选" if item.optional else "缺失")
        version = f" {item.version}" if item.version else ""
        print(f"[{flag}] {item.module:<12}{version:<18} {item.purpose}")
        if not item.ok:
            print(f"       {item.error}")
            if not item.optional:
                failed_core.append(item)

    print("-" * 64)
    if not failed_core:
        print("核心依赖齐全，可以运行：python run.py")
        return 0

    print("缺少核心依赖，按下面这条命令装（注意用同一个解释器）：")
    packages = " ".join(item.package for item in failed_core)
    print(f'  "{sys.executable}" -m pip install {packages}')
    print()
    print("如果 pip list 里有、这里仍然缺失，说明 pip 和 python 不是同一个：")
    print(f'  "{sys.executable}" -m pip -V')
    print("  （激活 conda 后仍装错，多半是 shell 里 pip 被 alias/缓存/别的 PATH 抢先；")
    print("    先执行 type -a pip 和 hash -r，或一律改用 python -m pip）")

    others = scan_other_interpreters()
    if others:
        print()
        print("PATH 上还有这些解释器：")
        usable = []
        for path, info in others:
            marks = " ".join(
                f"{name}{'✓' if info.get(name) else '✗'}"
                for name in ("PyQt5", "cv2", "insightface"))
            print(f"  {path:<34} {info.get('version', '?'):<10} {marks}")
            if all(info.get(name) for name in ("PyQt5", "cv2", "insightface")):
                usable.append(path)
        if usable:
            print()
            print("依赖其实装在下面这个解释器里，可以直接用它跑：")
            for path in usable:
                print(f'  "{path}" run.py')
    return 1
