"""Which pipeline stages are merged? Probe them without importing anything heavy
at module load, so the testbench runs (and says what is missing) on any tree."""

from __future__ import annotations

import importlib

STAGES = {
    "geometry": ("mfgr.geometry", "analyze"),
    "shop": ("mfgr.routing.shop", "demo_shop"),
    "routing": ("mfgr.routing", "draft_routing"),
    "inspection": ("mfgr.inspection", "draft_plan"),
    "drawing": ("mfgr.drawing", "draft_drawing"),
    "pipeline": ("mfgr.pipeline", "run"),
    "release": ("mfgr.carbon.queue", "release_via_queue"),
    "carbon_http": ("mfgr.carbon.http_backend", "HttpBackend"),
    "carbon_mock": ("testbench.carbon_mock.server", "serve"),
    "webhooks": ("mfgr.carbon.webhooks", "WebhookInbox"),
}

NOT_MERGED = "module not merged yet"


def probe(name: str):
    """Return (callable_or_class, None) or (None, human-readable reason)."""
    mod, attr = STAGES[name]
    try:
        m = importlib.import_module(mod)
    except ImportError as e:
        return None, f"{NOT_MERGED}: {mod} ({e})"
    fn = getattr(m, attr, None)
    if fn is None:
        return None, f"{NOT_MERGED}: {mod}.{attr}"
    return fn, None


def available() -> dict[str, str | None]:
    """stage -> None if available, else the reason it is not."""
    return {k: probe(k)[1] for k in STAGES}
