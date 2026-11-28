"""Shop setup and history import: spreadsheets in, ShopConfig and calibration rows out.

    load_shop_csv(work_centers_csv, materials_csv) -> ShopConfig
    rows_from_actuals(actuals_csv, drafts, shop)   -> HistoryImport (rows + skipped reasons)
    rows_from_edits(draft, shop)                   -> rows marked source=engineer_edit
    load_history(path, include_edits=False)        -> rows for mfgr.routing.calibration

CLI:
    python -m mfgr.shopio shop --work-centers wc.csv --materials mat.csv --out shop.json
    python -m mfgr.shopio history --actuals actuals.csv --data-dir /data --out history.jsonl
"""

from .history_csv import HistoryImport, load_history, rows_from_actuals, rows_from_edits, write_history
from .shop_csv import ShopCsvError, load_shop_csv, parse_materials, parse_work_centers, write_shop_json

__all__ = ["HistoryImport", "ShopCsvError", "load_history", "load_shop_csv", "parse_materials",
           "parse_work_centers", "rows_from_actuals", "rows_from_edits", "write_history", "write_shop_json"]
