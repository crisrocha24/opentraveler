"""Shared lookups for the exports: balloons, outside processes, approval stamp."""

from __future__ import annotations

from mfgr.model import Draft, DraftStatus, Operation, ShopConfig

APPROVED_STATES = {DraftStatus.approved, DraftStatus.releasing, DraftStatus.released}


def balloons(d: Draft) -> dict[str, tuple[int | None, str]]:
    """characteristic id -> (balloon number, view) from the drawing record."""
    out: dict[str, tuple[int | None, str]] = {}
    for dim in d.drawing.dimensions:
        if dim.characteristic_id and dim.characteristic_id not in out:
            out[dim.characteristic_id] = (dim.balloon, dim.view)
    return out


def char_number(d: Draft) -> dict[str, str]:
    """characteristic id -> the number shown on the sheet (balloon if drawn, else the id)."""
    b = balloons(d)
    return {c.id: (str(b[c.id][0]) if c.id in b and b[c.id][0] is not None else c.id)
            for c in d.inspection.characteristics}


def is_outside(op: Operation, shop: ShopConfig | None) -> bool:
    if shop is not None:
        wc = next((w for w in shop.work_centers if w.id == op.work_center_id), None)
        if wc is not None:
            return wc.kind == "outside"
    return op.work_center_id.upper().startswith("OSP") or op.description.lower().startswith("outside")


def outside_ops(d: Draft, shop: ShopConfig | None) -> list[Operation]:
    return [o for o in sorted(d.routing.operations, key=lambda o: o.seq) if is_outside(o, shop)]


def wc_name(op: Operation, shop: ShopConfig | None) -> str:
    if shop is not None:
        wc = next((w for w in shop.work_centers if w.id == op.work_center_id), None)
        if wc is not None:
            return wc.name
    return op.work_center_id


def approval_stamp(d: Draft, sha: str | None = None) -> tuple[bool, str]:
    """(approved, text). Exports of an unapproved draft carry a NOT APPROVED stamp."""
    if d.status in APPROVED_STATES and d.approved_by:
        s = f"Approved by {d.approved_by} {d.approved_at or ''}".strip()
        if sha:
            s += f"  sha256 {sha[:12]}"
        return True, s
    return False, f"NOT APPROVED - DRAFT ({d.status.value}) - DO NOT RELEASE TO THE FLOOR"
