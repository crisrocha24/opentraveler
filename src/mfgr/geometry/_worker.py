"""Subprocess entry: ``python -m mfgr.geometry._worker <step> <out_dir> <result.json>``.

Writes ``{"ok": true, "geometry": {...}}`` or ``{"ok": false, "error": "..."}`` to the
result file. Kept separate so an OCCT crash or hang on a hostile file cannot take
down the caller.
"""

from __future__ import annotations

import json
import sys
import traceback


def main(argv: list[str]) -> int:
    step_path, out_dir, result_path = argv[1], argv[2], argv[3]
    try:
        from ._analyze import analyze_in_process

        geo = analyze_in_process(step_path, out_dir)
        payload = {"ok": True, "geometry": geo.model_dump(mode="json")}
        rc = 0
    except Exception as exc:  # report, never raise across the process boundary
        payload = {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "trace": traceback.format_exc(limit=8),
        }
        rc = 3
    with open(result_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
