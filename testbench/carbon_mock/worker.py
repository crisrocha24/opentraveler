"""A release worker process that can be made to die mid-release.

    python -m testbench.carbon_mock.worker --url U --key K --queue Q --draft D.json --shop S.json
        [--die-after-response N] [--window-s W] [--lease-s L]

``--die-after-response N`` ends the process with ``os._exit`` as soon as the
N-th HTTP response arrives: the server has applied that call, the client never
learns the answer, nothing is cleaned up (like a power cut or SIGKILL).
"""

from __future__ import annotations

import argparse
import os
import random
import sys

from mfgr.carbon.http_backend import HttpBackend, TokenBucket
from mfgr.carbon.queue import ReleaseQueue, release_via_queue
from mfgr.model import Draft, ShopConfig


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--queue", required=True)
    ap.add_argument("--draft", required=True)
    ap.add_argument("--shop", required=True)
    ap.add_argument("--die-after-response", type=int, default=0)
    ap.add_argument("--window-s", type=float, default=1.0)
    ap.add_argument("--lease-s", type=float, default=900.0)
    a = ap.parse_args(argv)

    seen = [0]

    def on_response(_resp) -> None:
        seen[0] += 1
        if a.die_after_response and seen[0] >= a.die_after_response:
            os._exit(9)

    with open(a.draft, encoding="utf-8") as f:
        draft = Draft.model_validate_json(f.read())
    with open(a.shop, encoding="utf-8") as f:
        shop = ShopConfig.model_validate_json(f.read())
    q = ReleaseQueue(a.queue, lease_s=a.lease_s)
    be = HttpBackend(a.url, api_key=a.key, bucket=TokenBucket(18, a.window_s, 1), timeout_s=5,
                     backoff_base_s=0.002, backoff_cap_s=0.05, rng=random.Random(1),
                     event_hooks={"response": [on_response]})
    print(f"started pid={os.getpid()}", flush=True)
    r = release_via_queue(q, be, draft, shop, lease_s=a.lease_s)
    print(f"RESULT ok={r.ok} calls={be.calls} error={r.error}", flush=True)
    return 0 if r.ok else 1


if __name__ == "__main__":
    sys.exit(main())
