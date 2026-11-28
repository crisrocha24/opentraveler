"""Routing: rules-based operation selection, physics/standard-data times,
calibration against shop history, and per-line confidence.

Entry points:
    draft_routing(part, geo, shop, history=None) -> Routing
    shop.demo_shop() -> ShopConfig
    operation_features(part, geo, shop) -> {seq: features}   # store with released ops
    synthetic.synthetic_history(shop, ...) -> history rows   # for tests / demos
"""

from .calibration import Calibrator
from .draft import draft_routing, operation_features

__all__ = ["Calibrator", "draft_routing", "operation_features"]
