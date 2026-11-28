"""Run the Carbon mock on a free local port in a background thread.

    with serve(MockConfig(window_s=1.0)) as srv:
        backend = HttpBackend(srv.url, api_key=srv.key, ...)

Or standalone: ``python -m testbench.carbon_mock.server --port 8790``.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import socket
import threading
import time
from collections.abc import Iterator

import httpx
import uvicorn

from testbench.carbon_mock.app import CarbonMock, MockConfig

DEFAULT_KEY = "crbn_test_key_a"
COMPANY = "co_test"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class MockServer:
    def __init__(self, mock: CarbonMock, port: int):
        self.mock = mock
        self.port = port
        self.url = f"http://127.0.0.1:{port}"
        self.key = DEFAULT_KEY
        self.company = COMPANY
        cfg = uvicorn.Config(mock.asgi, host="127.0.0.1", port=port, log_level="critical",
                             access_log=False, lifespan="off", timeout_keep_alive=30)
        self._server = uvicorn.Server(cfg)
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    @property
    def state(self):
        return self.mock.state

    def start(self) -> MockServer:
        self._thread.start()
        deadline = time.monotonic() + 15
        while not self._server.started:
            if time.monotonic() > deadline or not self._thread.is_alive():
                raise RuntimeError("carbon mock did not start")
            time.sleep(0.02)
        return self

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(10)

    def faults(self, rates: dict[str, float] | None = None, forced: list[str | None] | None = None,
               only_ops: list[str] | None = None) -> None:
        self.mock.faults.set(rates, forced, set(only_ops) if only_ops else None)

    def seed_default_shop(self) -> None:
        from testbench.carbon_mock.fixtures import seed_shop
        seed_shop(self.mock.state, self.company)


@contextlib.contextmanager
def serve(cfg: MockConfig | None = None, *, seed_shop: bool = True) -> Iterator[MockServer]:
    srv = MockServer(CarbonMock(cfg), free_port()).start()
    try:
        if seed_shop:
            srv.seed_default_shop()
        yield srv
    finally:
        srv.stop()


def main() -> None:
    ap = argparse.ArgumentParser(description="Carbon API mock")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--window-s", type=float, default=60.0)
    ap.add_argument("--config", help="JSON MockConfig overrides")
    a = ap.parse_args()
    over = json.loads(a.config) if a.config else {}
    cfg = MockConfig(window_s=a.window_s, **over)
    srv = MockServer(CarbonMock(cfg), a.port).start()
    srv.seed_default_shop()
    print(f"carbon mock on {srv.url} key={srv.key}", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.stop()


def wait_ready(url: str, timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            httpx.get(f"{url}/api/v1/openapi.json", timeout=1.0)
            return
        except httpx.HTTPError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)


if __name__ == "__main__":
    main()
