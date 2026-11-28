"""Quote sheet from a draft: cost per part at several quantities, from the
routing times and the shop's own rates. Numbers come from code only.

Per operation and quantity q:
    setup cost  = setup_min / 60 * (labor rate + machine rate)
    run cost    = q * (run_min / 60 * labor rate + machine_min / 60 * machine rate)
    per part    = (setup cost + run cost) / q

Outside processing has no time in the routing; its cost is a blank line that
must be priced by purchasing (supplier, lot charge, lead time). Material is
not priced: the shop config holds no material prices yet (see the panel gap
list), so the sheet says so instead of guessing. Every line keeps its
confidence flag, so an estimator sees which times are calibrated.

    quote_rows(draft, shop, quantities=(1, 5, 25, 100)) -> list[dict]
    write_quote_csv(draft, shop, path, quantities=...)
"""

from __future__ import annotations

import csv
from pathlib import Path

from mfgr.model import Draft, ShopConfig

from ._common import is_outside

DEFAULT_QTYS = (1, 5, 25, 100)


def quote_rows(d: Draft, shop: ShopConfig, quantities=DEFAULT_QTYS) -> list[dict]:
    wcs = {w.id: w for w in shop.work_centers}
    rows: list[dict] = []
    totals = {q: 0.0 for q in quantities}
    for op in sorted(d.routing.operations, key=lambda o: o.seq):
        wc = wcs.get(op.work_center_id)
        row = {"seq": op.seq, "work_center": op.work_center_id, "description": op.description,
               "setup_min": round(op.setup_min, 2), "run_min": round(op.run_min_per_part, 3),
               "machine_min": round(op.machine_min_per_part, 3),
               "ready": op.confidence.ready, "note": ""}
        if is_outside(op, shop):
            row["note"] = "outside process: price, lot charge and lead time from the supplier"
            for q in quantities:
                row[f"per_part_{q}"] = None
            rows.append(row)
            continue
        if wc is None:
            row["note"] = f"work center {op.work_center_id} not in the shop config"
            for q in quantities:
                row[f"per_part_{q}"] = None
            rows.append(row)
            continue
        setup_cost = op.setup_min / 60.0 * (wc.labor_rate_per_hr + wc.machine_rate_per_hr)
        run_cost = (op.run_min_per_part / 60.0 * wc.labor_rate_per_hr
                    + op.machine_min_per_part / 60.0 * wc.machine_rate_per_hr)
        row["setup_cost"] = round(setup_cost, 2)
        row["run_cost_per_part"] = round(run_cost, 2)
        if not op.confidence.ready:
            row["note"] = "time not confirmed: " + "; ".join(op.confidence.reasons)
        for q in quantities:
            v = (setup_cost + q * run_cost) / q
            row[f"per_part_{q}"] = round(v, 2)
            totals[q] += v
        rows.append(row)
    total = {"seq": "", "work_center": "", "description": "TOTAL processing (excl. material, outside processing)",
             "setup_min": round(sum(o.setup_min for o in d.routing.operations), 2), "run_min": "", "machine_min": "",
             "ready": all(o.confidence.ready for o in d.routing.operations),
             "note": "material not priced: add the stock cost per part"}
    for q in quantities:
        total[f"per_part_{q}"] = round(totals[q], 2)
    rows.append(total)
    return rows


def write_quote_csv(d: Draft, shop: ShopConfig, path: str | Path, quantities=DEFAULT_QTYS) -> Path:
    rows = quote_rows(d, shop, quantities)
    cols = ["seq", "work_center", "description", "setup_min", "run_min", "machine_min", "setup_cost",
            "run_cost_per_part"] + [f"per_part_{q}" for q in quantities] + ["ready", "note"]
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k, "")) for k in cols})
    return p
