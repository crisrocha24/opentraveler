"""CLI for shop setup and history import. See ``mfgr.shopio``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mfgr.model import ShopConfig

from . import load_shop_csv, rows_from_actuals, rows_from_edits, write_history, write_shop_json
from .shop_csv import ShopCsvError


def _drafts(data_dir: Path) -> dict:
    """Latest draft per (part number, revision) from the API's store."""
    from mfgr.api.store import Store

    store = Store(data_dir / "mfgr.sqlite3")
    out = {}
    for row in store.list_drafts():
        d = store.get_draft(row["id"])
        out[(d.part.part_number, d.part.revision)] = d  # later rows win
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m mfgr.shopio")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("shop", help="work centers + materials CSV -> ShopConfig JSON")
    s.add_argument("--work-centers", required=True)
    s.add_argument("--materials", required=True)
    s.add_argument("--name", default="My shop")
    s.add_argument("--out", required=True)
    h = sub.add_parser("history", help="actuals CSV (+ review edits) -> history JSONL")
    h.add_argument("--actuals")
    h.add_argument("--data-dir", required=True, help="MFGR_DATA_DIR of the running install")
    h.add_argument("--shop", help="ShopConfig JSON (default: MFGR_SHOP_CONFIG or the demo shop)")
    h.add_argument("--edits", action="store_true", help="also write review edits (source=engineer_edit)")
    h.add_argument("--out", required=True)
    a = ap.parse_args(argv)

    if a.cmd == "shop":
        try:
            shop = load_shop_csv(a.work_centers, a.materials, a.name)
        except ShopCsvError as e:
            print(e, file=sys.stderr)
            return 2
        write_shop_json(shop, a.out)
        print(f"{len(shop.work_centers)} work centers, {len(shop.materials)} materials -> {a.out}")
        return 0

    if a.shop:
        shop = ShopConfig.model_validate_json(Path(a.shop).read_text(encoding="utf-8"))
    else:
        from mfgr.pipeline import load_shop

        shop = load_shop()
    drafts = _drafts(Path(a.data_dir))
    rows: list[dict] = []
    if a.actuals:
        imp = rows_from_actuals(a.actuals, drafts, shop)
        print(imp.summary())
        for s_ in imp.skipped:
            print("  skipped " + s_)
        rows += imp.rows
    if a.edits:
        for d in drafts.values():
            rows += rows_from_edits(d, shop)
    write_history(rows, a.out)
    print(f"{len(rows)} rows appended to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
