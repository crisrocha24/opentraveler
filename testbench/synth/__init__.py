"""Seeded synthetic job-shop parts: STEP + ground-truth JSON per part.

    python -m testbench.synth --n 1000 --seed 1 --out <dir> [--validate] [--workers 8]

Part ``i`` of seed ``s`` depends only on (s, i): any subset can be regenerated
and the truth JSON is byte-identical across runs.
"""

from __future__ import annotations

import json
import os
import random
from pathlib import Path

from testbench import TRUTH_SCHEMA

# material codes stocked by mfgr.routing.shop.demo_shop() (kept here so synth needs no mfgr import)
SHOP_MATERIALS = {"AL6061-T6", "AL7075-T6", "SS304", "CS1018", "AS4140", "A36", "POM"}

FAMILY_ORDER = ["plate", "l_bracket", "housing", "shaft", "bushing", "sheet_bracket", "weldment"]


def part_rng(seed: int, index: int) -> random.Random:
    return random.Random(f"mfgr-testbench:{seed}:{index}")


def family_for(index: int) -> str:
    """Round-robin so any N gives a balanced family mix."""
    return FAMILY_ORDER[index % len(FAMILY_ORDER)]


def build_truth(index: int, seed: int, family: str, spec: dict, rng: random.Random) -> dict:
    from .families import FAMILIES, FINISHES
    from .truth import characteristics, cylinders_from_features, drawing_dims, r3

    code, _, materials = FAMILIES[family]
    pid = f"TB-{code}-{seed:02d}{index:04d}"
    mn, mx = spec["bbox"]["min"], spec["bbox"]["max"]
    size = tuple(r3(b - a) for a, b in zip(mn, mx))
    feats = spec["features"].items
    chars = characteristics(feats, size)
    part_input = {
        "part_number": pid,
        "revision": "A",
        "description": spec["description"],
        "material": rng.choice(materials),
        "quantity": rng.choice([1, 5, 10, 25, 50, 100]),
        "finish": rng.choice(FINISHES) if family not in ("weldment",) else rng.choice([None, "paint"]),
    }
    ops = [dict(o) for o in spec["operations"]]
    expected_questions = []
    if part_input["material"] not in SHOP_MATERIALS:
        expected_questions.append("material")
    fin = part_input["finish"]
    if fin and "anodize" in fin:
        # the demo shop has an outside anodize work center: after deburr, before inspection
        at = next(i for i, o in enumerate(ops) if o["kind"] == "inspect")
        ops.insert(at, {"seq": 0, "kind": "outside", "description": f"Outside processing: {fin}",
                        "setup_axis": None, "feature_ids": []})
    elif fin:
        expected_questions.append("finish")  # no work center for it: the draft must ask
    for i, o in enumerate(ops):
        o["seq"] = 10 * (i + 1)
    return {
        "schema": TRUTH_SCHEMA,
        "part_id": pid,
        "index": index,
        "seed": seed,
        "family": family,
        "step_file": f"{pid}.step",
        "part_input": part_input,
        "expected_questions": expected_questions,
        "params": spec["params"],
        "bodies": spec["bodies"],
        "bbox": {"min": [r3(v) for v in mn], "max": [r3(v) for v in mx]},
        "bbox_size": list(size),
        "volume_mm3": r3(spec["volume_mm3"]),
        "stock": spec["stock"],
        "is_rotational": spec["is_rotational"],
        "is_sheet_metal": spec["is_sheet_metal"],
        "sheet_thickness_mm": spec["sheet_thickness_mm"],
        "features": feats,
        "feature_counts": spec["features"].counts(),
        "operations_expected": ops,
        "characteristics_expected": chars,
        "characteristic_count": len(chars),
        "drawing_required_dims": drawing_dims(chars),
        "measure_checks": {"cylinders": cylinders_from_features(feats)},
    }


def generate_one(index: int, seed: int, out_dir: str | os.PathLike) -> dict:
    from build123d import export_step

    from .families import FAMILIES

    family = family_for(index)
    rng = part_rng(seed, index)
    shape, spec = FAMILIES[family][1](rng)
    truth = build_truth(index, seed, family, spec, rng)
    out = Path(out_dir)
    (out / "parts").mkdir(parents=True, exist_ok=True)
    export_step(shape, str(out / "parts" / truth["step_file"]))
    (out / "parts" / f"{truth['part_id']}.json").write_text(json.dumps(truth, indent=1, sort_keys=True))
    return truth


def load_truths(out_dir: str | os.PathLike) -> list[dict]:
    parts = Path(out_dir) / "parts"
    return sorted((json.loads(p.read_text()) for p in parts.glob("*.json")), key=lambda t: (t["seed"], t["index"]))
