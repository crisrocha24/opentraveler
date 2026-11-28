"""One process pool for the testbench: spawn start method on every platform (fork
after the in-process Carbon mock or OCCT has started threads can deadlock the
children), inline when workers <= 1, and a hard deadline that kills the workers and
raises instead of waiting forever. A worker that dies is reported by the executor
(BrokenProcessPool) rather than leaving the parent waiting."""

from __future__ import annotations

import multiprocessing
import os
import time
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor, TimeoutError as FuturesTimeout, as_completed


class PoolDeadline(RuntimeError):
    pass


def deadline_from_env(default: float | None = None) -> float | None:
    v = os.environ.get("MFGR_TB_DEADLINE_S")
    return float(v) if v else default


def _kill(ex: ProcessPoolExecutor) -> None:
    procs = list((getattr(ex, "_processes", None) or {}).values())
    for p in procs:
        try:
            p.kill()
        except Exception:  # noqa: BLE001
            pass
    ex.shutdown(wait=False, cancel_futures=True)


def run_all(fn: Callable, args: Iterable[tuple], workers: int, deadline_s: float | None = None) -> Iterator:
    """Yield fn(*a) for each a, in completion order."""
    args = list(args)
    t_end = None if deadline_s is None else time.monotonic() + deadline_s
    if workers <= 1:
        for a in args:
            if t_end is not None and time.monotonic() > t_end:
                raise PoolDeadline(f"deadline of {deadline_s:.0f} s passed")
            yield fn(*a)
        return
    ex = ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"))
    ok = False
    try:
        futs = [ex.submit(fn, *a) for a in args]
        left = None if t_end is None else max(0.1, t_end - time.monotonic())
        try:
            for f in as_completed(futs, timeout=left):
                yield f.result()
        except FuturesTimeout:
            done = sum(f.done() for f in futs)
            raise PoolDeadline(f"deadline of {deadline_s:.0f} s passed with {done}/{len(futs)} jobs done") from None
        ok = True
    finally:
        if ok:
            ex.shutdown(wait=True)
        else:
            _kill(ex)
