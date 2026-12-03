# Python-SmartGlasses

PyQt5 桌面版人脸识别：DroidCam 采集 → InsightFace 识别 → 双窗回显 + 局域网开放 + 人脸库录入。

![实时监控](/docs/screenshots/live.png)

## 快速开始

```powershell
conda create -n smartglasses python=3.10 -y
conda activate smartglasses
pip install -r requirements.txt
python run.py
```

首次启动会后台下载 `buffalo_l` 模型；**窗口会先出来**，不用等模型。

> 装完仍提示缺少依赖（`pip list` 里却有）？先跑 `python run.py --doctor`，
> 它会告诉你到底用的是哪个 Python、哪个依赖 import 失败、为什么。

详细步骤、配置项与排错见 **[运行方法.md](运行方法.md)**。

## 特性

- **GUI 先起，检测后启**：不点「开始检测」不碰摄像头，模型后台加载
- **双窗对比**：左原始 / 右识别，可开启同步模式
- **人脸库可视化录入**：选图或抓拍、单脸校验、增删即时生效
- **局域网回显合并到主界面**：一个开关 + 可复制地址 + 可选二维码
- **全参数设置页**：27 个参数，标注"立即 / 下次开始 / 重启"生效方式
- **无界面模式**：`python run.py --headless` 复用同一套流水线
- **缺依赖降级**：没装 insightface 也能启动，只是不识别

## 三个页面

| 实时监控                             | 人脸库                                 | 设置                                   |
| -------------------------------- | ----------------------------------- | ------------------------------------ |
| ![实时](docs/screenshots/live.png) | ![人脸库](docs/screenshots/enroll.png) | ![设置](docs/screenshots/settings.png) |

## 结构

```
Python-SmartGlasses/
├── run.py                 # 入口
├── requirements.txt
├── config.example.json    # 全部配置项
├── docs/screenshots/
├── tools/                 # 冒烟测试、离线底库导出
└── smartglasses/
    ├── app/               # 配置（PARAMS 单一数据源）、装配、CLI
    ├── domain/            # 实体，不依赖 Qt / cv2
    ├── core/              # FrameHub、相机、引擎、底库、标注、未知人脸
    ├── features/          # LiveSession（QThread 采集/推理）、录入服务
    ├── platforms/         # 局域网 HTTP 网关、眼镜接口（空实现）
    └── ui/                # MainWindow、三页、控件
```
