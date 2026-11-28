"""Build every hero part into examples/hero/out/ (STEP) and optionally render PNGs.

usage: python examples/hero/make_all.py [--render] [--only name,name]
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

PARTS = [
    "robot_elbow_bracket",
    "gearbox_housing",
    "quad_motor_mount",
    "spindle_shaft",
    "sheet_enclosure",
    "heatsink_block",
    "pump_hub",
    "welded_bracket",
]

ALUMINIUM = (0.80, 0.83, 0.87)   # cool silver
STEEL = (0.56, 0.61, 0.68)       # darker blue-grey
STAINLESS = (0.78, 0.76, 0.72)   # slightly warm
COLORS = {  # rendering only
    "robot_elbow_bracket": ALUMINIUM,
    "gearbox_housing": (0.76, 0.78, 0.81),
    "quad_motor_mount": ALUMINIUM,
    "spindle_shaft": STEEL,
    "sheet_enclosure": ALUMINIUM,
    "heatsink_block": ALUMINIUM,
    "pump_hub": STAINLESS,
    "welded_bracket": STEEL,
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--render", action="store_true", help="also write img/<name>.png and img/<name>_dark.png")
    ap.add_argument("--only", default="", help="comma-separated part names")
    args = ap.parse_args()
    out = HERE / "out"
    img = HERE / "img"
    out.mkdir(exist_ok=True)
    names = [n for n in PARTS if not args.only or n in args.only.split(",")]
    summary, failed = {}, []
    for name in names:
        t0 = time.time()
        try:
            mod = importlib.import_module(name)
            part = mod.build()
            from _common import valid
            if not valid(part):
                raise RuntimeError("shape is not valid")
            from _common import save
            step = save(part, name, out)
            bb = part.bounding_box()
            info = {
                "step": str(step.relative_to(HERE)),
                "volume_mm3": round(part.volume, 1),
                "faces": len(part.faces()),
                "solids": len(part.solids()),
                "bbox_mm": [round(bb.size.X, 2), round(bb.size.Y, 2), round(bb.size.Z, 2)],
            }
            if args.render:
                from render import render
                shape = part
                for axis, angle in getattr(mod, "RENDER_ROTATE", []):
                    shape = shape.rotate(axis, angle)
                img.mkdir(exist_ok=True)
                render(shape, img / f"{name}.png", view=getattr(mod, "VIEW", (1, -1.3, 1)),
                       color=COLORS.get(name, (0.74, 0.77, 0.81)), dark_variant=img / f"{name}_dark.png")
            info["seconds"] = round(time.time() - t0, 1)
            summary[name] = info
            print(f"OK   {name}: {info}")
        except Exception:  # noqa: BLE001
            failed.append(name)
            print(f"FAIL {name}\n{traceback.format_exc()}")
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(f"SUMMARY built={len(summary)} failed={len(failed)} {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
