"""Number and tolerance formatting (ASME metric style: no trailing zeros)."""

from __future__ import annotations

GENERAL_TOL_NAME = "ISO 2768-m"

# ISO 2768 class m (medium), linear dimensions: (upper bound of nominal range mm, +/- mm)
_ISO2768_M = [(0.5, None), (3, 0.1), (6, 0.1), (30, 0.2), (120, 0.3), (400, 0.5),
              (1000, 0.8), (2000, 1.2), (4000, 2.0)]


def general_tol(nominal: float, unit: str) -> float | None:
    """+/- of the general tolerance for this nominal, or None if the general
    note does not cover it (angles are always toleranced explicitly)."""
    if unit != "mm":
        return None
    n = abs(nominal)
    if n < 0.5:
        return None
    for upper, tol in _ISO2768_M:
        if n <= upper:
            return tol
    return None


def num(v: float) -> str:
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def tol_suffix(nominal: float, plus: float, minus: float, unit: str) -> str:
    """'' when the general tolerance applies exactly, else the explicit tolerance."""
    g = general_tol(nominal, unit)
    if g is not None and abs(plus - g) < 1e-9 and abs(minus - g) < 1e-9:
        return ""
    deg = "°" if unit == "deg" else ""
    if abs(plus - minus) < 1e-9:
        return f" ±{num(plus)}{deg}"
    p = "0" if abs(plus) < 1e-12 else f"+{num(plus)}"
    m = "0" if abs(minus) < 1e-12 else f"-{num(minus)}"
    return f" {p}/{m}{deg}"


def value_text(nominal: float, unit: str) -> str:
    return num(nominal) + ("°" if unit == "deg" else "")
