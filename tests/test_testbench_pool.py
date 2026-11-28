"""The testbench pool fails fast instead of hanging: deadline and dead workers."""

import os
import sys
import time
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from testbench.pool import PoolDeadline, run_all  # noqa: E402

pytestmark = pytest.mark.timeout(60, method="thread")


def _square(x):
    return x * x


def _hang(x):
    time.sleep(3600)


def _die(x):
    os._exit(9)


def test_results_inline_and_pooled():
    assert sorted(run_all(_square, [(i,) for i in range(5)], 1)) == [0, 1, 4, 9, 16]
    assert sorted(run_all(_square, [(i,) for i in range(5)], 2)) == [0, 1, 4, 9, 16]


def test_deadline_kills_hung_workers():
    t0 = time.monotonic()
    with pytest.raises(PoolDeadline):
        list(run_all(_hang, [(1,), (2,)], 2, deadline_s=3))
    assert time.monotonic() - t0 < 30


def test_dead_worker_is_reported():
    with pytest.raises(BrokenProcessPool):
        list(run_all(_die, [(1,), (2,)], 2, deadline_s=30))
