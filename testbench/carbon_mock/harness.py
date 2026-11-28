"""Helpers shared by tests/test_carbon_http_*: a fast backend pointed at a mock server."""

from __future__ import annotations

import random

from mfgr.carbon.http_backend import HttpBackend, TokenBucket


def fast_backend(srv, *, key: str | None = None, rate: float = 18.0, per: float | None = None,
                 timeout_s: float = 2.0, seed: int = 0, **kw) -> HttpBackend:
    """A backend whose bucket matches the mock's window (18 per window, like 18/min against 20/min)."""
    per = srv.mock.cfg.window_s if per is None else per
    kw.setdefault("backoff_base_s", 0.002)
    kw.setdefault("backoff_cap_s", 0.05)
    kw.setdefault("max_attempts", 12)
    return HttpBackend(srv.url, api_key=key or srv.key, bucket=TokenBucket(rate, per, 1.0), timeout_s=timeout_s,
                       rng=random.Random(seed), **kw)


def http_count(srv) -> int:
    return srv.mock.requests
