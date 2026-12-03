"""应用装配：一个地方创建所有长生命周期对象。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from ..core.hub import FrameHub
from ..features.live_session import LiveSession
from ..platforms.glasses import NullGlassesAdapter
from ..platforms.lan_gateway import LanGateway
from .config import Settings, SettingsStore

@dataclass
class AppContext:
    store: SettingsStore
    settings: Settings
    hub: FrameHub
    session: LiveSession
    gateway: LanGateway


def build_context(config_path: Optional[Path] = None,
                  settings: Optional[Settings] = None) -> AppContext:
    store = SettingsStore(config_path)
    if settings is None:
        settings, _warnings = store.load()
    hub = FrameHub()
    session = LiveSession(settings, hub)
    session.set_glasses(NullGlassesAdapter())  # 眼镜接口：先接空实现
    gateway = LanGateway(hub)
    gateway.fps = settings.lan_fps
    return AppContext(store=store, settings=settings, hub=hub,
                      session=session, gateway=gateway)
