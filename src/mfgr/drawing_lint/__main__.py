"""python -m mfgr.drawing_lint SHEET.svg [--plan P] [--meta M] [--drawing D] [--geometry G] [--json]

Exit status: 0 when the sheet passes the linter's share of the gate, 1 when it
does not, 2 on bad input.
"""

from __future__ import annotations

import argparse
import json
import sys

from . import lint, verdict


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="mfgr.drawing_lint", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("svg", nargs="?", help="drawing SVG (defaults to the drawing record's svg_path)")
    ap.add_argument("--plan", help="InspectionPlan JSON or the pipeline summary.json")
    ap.add_argument("--meta", help="part requirements JSON (examples/hero/*.meta.json)")
    ap.add_argument("--drawing", help="Drawing record JSON")
    ap.add_argument("--geometry", help="PartGeometry JSON")
    ap.add_argument("--json", action="store_true", help="print findings as JSON")
    a = ap.parse_args(argv)
    try:
        found = lint(a.svg, plan=a.plan, meta=a.meta, drawing=a.drawing, geometry=a.geometry)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    ok, counts = verdict(found)
    if a.json:
        print(json.dumps({"pass": ok, "counts": counts, "findings": [v.to_dict() for v in found]}, indent=1,
                         ensure_ascii=False))
    else:
        for v in found:
            print(v)
        print(f"{'PASS' if ok else 'FAIL'}  critical={counts['critical']} major={counts['major']} "
              f"minor={counts['minor']}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
