from __future__ import annotations

from ..config import Settings


def make_feed(settings: Settings, store):
    if settings.mode == "upstox":
        from .upstox import UpstoxFeed
        return UpstoxFeed(settings, store)
    if settings.mode == "kite":
        from .kite import KiteFeed
        return KiteFeed(settings, store)
    from .demo import DemoFeed
    return DemoFeed(settings, store)
