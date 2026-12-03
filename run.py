#!/usr/bin/env python
"""SmartGlasses 启动入口。

    python run.py              # 图形界面（PyQt5）
    python run.py --headless   # 无界面服务模式
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from smartglasses.app.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
