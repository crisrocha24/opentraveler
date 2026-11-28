"""Default (general) tolerances for dimensions that carry no explicit tolerance.

This is our shop's own general-tolerance class, in the style of a "medium"
general-tolerance standard: the allowed deviation grows with the nominal size.
The steps and values below were chosen for this project; they are not copied
from any standard. A default tolerance is only a proposal: characteristics
that use it are never marked ready until an engineer confirms them.
"""

from __future__ import annotations

# (upper bound of nominal size in mm, +/- deviation in mm)
LINEAR_STEPS: tuple[tuple[float, float], ...] = (
    (6.0, 0.10),
    (30.0, 0.15),
    (120.0, 0.25),
    (400.0, 0.40),
    (1000.0, 0.70),
    (2000.0, 1.10),
    (float("inf"), 1.80),
)

# radii and chamfer sizes
EDGE_STEPS: tuple[tuple[float, float], ...] = (
    (3.0, 0.20),
    (6.0, 0.50),
    (float("inf"), 1.00),
)

# angles: (upper bound of the shorter leg length in mm, +/- degrees)
ANGLE_STEPS: tuple[tuple[float, float], ...] = (
    (10.0, 1.00),
    (50.0, 0.50),
    (120.0, 0.30),
    (400.0, 0.20),
    (float("inf"), 0.10),
)

SHEET_BEND_DEG = 1.0  # formed angles on a press brake


def _lookup(steps: tuple[tuple[float, float], ...], x: float) -> float:
    x = abs(x)
    for upper, dev in steps:
        if x <= upper:
            return dev
    return steps[-1][1]


def linear(nominal: float) -> float:
    return _lookup(LINEAR_STEPS, nominal)


def edge(nominal: float) -> float:
    return _lookup(EDGE_STEPS, nominal)


def angle(leg_mm: float | None, sheet: bool = False) -> float:
    if sheet:
        return SHEET_BEND_DEG
    return _lookup(ANGLE_STEPS, leg_mm if leg_mm is not None else 50.0)
