"""2D drawing generation: third-angle views by exact HLR, rule-based dimensions,
balloons tied to inspection characteristics, title block, SVG/PDF/DXF output and
self-checks."""

from .draft import draft_drawing

__all__ = ["draft_drawing"]
