"""把一个人脸库目录导出成跨端可用的离线产物。

    python tools/build_gallery.py --library faces --out build

产出：
    build/gallery.bin     N×512 float32（已 L2 归一化）
    build/names.json      ["张三", "李四", ...]，与行一一对应
    build/manifest.json   模型、条数、时间、指纹

移动端只做「加载矩阵 + 点积 + 取 top1」，不需要跑 enrollment。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from smartglasses.app.config import Settings, resolve_path  # noqa: E402
from smartglasses.core.engine import create_engine  # noqa: E402
from smartglasses.core.gallery import build  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="导出 gallery.bin + names.json")
    parser.add_argument("--library", default=None, help="人脸库目录（默认读配置文件）")
    parser.add_argument("--out", default="build", help="输出目录")
    parser.add_argument("--config", default=None, help="配置文件路径")
    args = parser.parse_args()

    settings = Settings()
    if args.config:
        from smartglasses.app.config import SettingsStore
        settings, _ = SettingsStore(Path(args.config)).load()
    library = Path(args.library) if args.library else resolve_path(settings.library)

    print(f"[gallery] 读取 {library}")
    engine, error = create_engine(settings.model, settings.model_root, settings.det_size,
                                  settings.det_thresh, settings.min_face, settings.threads)
    if error:
        print(f"[error] 模型不可用：{error}")
        return 1

    gallery = build(engine, library, resolve_path(settings.cache_dir), settings.model,
                    use_cache=False, progress=lambda p, t: print(f"  {t}"))
    people = [p.name for p in gallery.people()]
    if not gallery:
        print("[warn] 底库为空（每张图必须恰好一张脸）")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    matrix = gallery.matrix
    names = gallery.names
    matrix.astype(np.float32).tofile(out / "gallery.bin")
    (out / "names.json").write_text(json.dumps(names, ensure_ascii=False, indent=2),
                                    encoding="utf-8")

    manifest = {
        "model": settings.model,
        "det_size": settings.det_size,
        "count": len(names),
        "dim": int(matrix.shape[1]) if matrix.size else 512,
        "people": people,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source": str(library),
        "sha256": hashlib.sha256(matrix.tobytes()).hexdigest() if matrix.size else "",
    }
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
    print(f"[done] {len(names)} 条特征 → {out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
