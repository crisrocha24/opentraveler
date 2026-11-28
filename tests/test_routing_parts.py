"""Hand-built PartGeometry fixtures shared by the routing and inspection tests.
(No geometry module needed: every number here is written by hand.)"""

from __future__ import annotations

from mfgr.model import BBox, Feature, FeatureKind, PartGeometry, PartInput, StockKind, Tolerance, Vec3

K = FeatureKind


def v(x, y, z) -> Vec3:
    return Vec3(x=x, y=y, z=z)


def pmi(t: float) -> Tolerance:
    return Tolerance(plus=t, minus=t, source="pmi")


def bracket(material: str | None = "6061-T6", quantity: int | None = 25, finish: str | None = "none"):
    """100 x 60 x 20 machined block: holes from +Z, -Z and +X, a tight pocket."""
    feats = [
        Feature(id="F001", kind=K.planar_face, axis=v(0, 0, 1), params={"length": 100, "width": 60},
                location=v(50, 30, 20)),
        Feature(id="F002", kind=K.through_hole, axis=v(0, 0, 1), params={"diameter": 6.6, "depth": 20},
                location=v(10, 10, 20)),
        Feature(id="F003", kind=K.through_hole, axis=v(0, 0, 1), params={"diameter": 6.6, "depth": 20},
                location=v(90, 10, 20), tolerance=pmi(0.05)),
        Feature(id="F004", kind=K.threaded_hole, axis=v(0, 0, 1), params={"diameter": 6.0, "depth": 12},
                location=v(50, 50, 20)),
        Feature(id="F005", kind=K.pocket, axis=v(0, 0, 1), params={"length": 40, "width": 20, "depth": 8},
                location=v(50, 30, 20), tolerance=pmi(0.02)),
        Feature(id="F006", kind=K.through_hole, axis=v(1, 0, 0), params={"diameter": 8.0, "depth": 100},
                location=v(100, 30, 10)),
        Feature(id="F007", kind=K.blind_hole, axis=v(0, 0, -1), params={"diameter": 5.0, "depth": 10},
                location=v(30, 45, 0)),
        Feature(id="F008", kind=K.chamfer, params={"size": 0.5, "length": 320}),
    ]
    geo = PartGeometry(
        source_file="bracket.step", bbox=BBox(min=v(0, 0, 0), max=v(100, 60, 20)),
        volume_mm3=100 * 60 * 20 - 40 * 20 * 8 - 3000, surface_area_mm2=2 * (6000 + 2000 + 1200) + 2000,
        face_count=30, is_rotational=False, is_sheet_metal=False, stock=StockKind.plate,
        stock_size_mm=(103.0, 63.0, 23.0), removed_volume_mm3=103 * 63 * 23 - (100 * 60 * 20 - 40 * 20 * 8 - 3000),
        features=feats, has_pmi=True)
    part = PartInput(part_number="BRK-100", revision="A", description="Test bracket", material=material,
                     quantity=quantity, finish=finish, step_path="bracket.step")
    return part, geo


def shaft(material: str | None = "4140", quantity: int | None = 50):
    """Stepped shaft 40 dia x 150 with a center hole and a cross hole."""
    feats = [
        Feature(id="F001", kind=K.turned_diameter, axis=v(1, 0, 0), params={"diameter": 38.0, "length": 110},
                location=v(55, 0, 0), tolerance=pmi(0.01)),
        Feature(id="F002", kind=K.turned_diameter, axis=v(1, 0, 0), params={"diameter": 25.0, "length": 40},
                location=v(130, 0, 0)),
        Feature(id="F003", kind=K.planar_face, axis=v(1, 0, 0), params={"area": 1134.0}, location=v(150, 0, 0)),
        Feature(id="F004", kind=K.blind_hole, axis=v(1, 0, 0), params={"diameter": 6.8, "depth": 15},
                location=v(150, 0, 0)),
        Feature(id="F005", kind=K.through_hole, axis=v(0, 0, 1), params={"diameter": 5.0, "depth": 38},
                location=v(40, 0, 0)),
        Feature(id="F006", kind=K.chamfer, axis=v(1, 0, 0), params={"size": 1.0, "diameter": 38.0}),
    ]
    geo = PartGeometry(
        source_file="shaft.step", bbox=BBox(min=v(0, -19, -19), max=v(150, 19, 19)),
        volume_mm3=3.1416 / 4 * (38 ** 2 * 110 + 25 ** 2 * 40), surface_area_mm2=17000.0, face_count=14,
        is_rotational=True, is_sheet_metal=False, stock=StockKind.bar_round, stock_size_mm=(155.0, 41.0, 41.0),
        removed_volume_mm3=3.1416 / 4 * 41 ** 2 * 155 - 3.1416 / 4 * (38 ** 2 * 110 + 25 ** 2 * 40),
        features=feats, has_pmi=True)
    part = PartInput(part_number="SHF-200", material=material, quantity=quantity, finish="none",
                     step_path="shaft.step")
    return part, geo


def sheet_bracket(material: str | None = "A36", quantity: int | None = 100):
    """2 mm sheet, flat 300 x 150, two 90 degree bends."""
    feats = [Feature(id="F001", kind=K.outer_profile, axis=v(0, 0, 1), params={"length": 900.0})]
    for i, x in enumerate((30, 120, 180, 270), start=2):
        feats.append(Feature(id=f"F{i:03d}", kind=K.through_hole, axis=v(0, 0, 1), params={"diameter": 6.6},
                             location=v(x, 75, 0)))
    feats.append(Feature(id="F006", kind=K.slot, axis=v(0, 0, 1), params={"length": 30, "width": 6, "depth": 2},
                         location=v(150, 40, 0)))
    feats.append(Feature(id="F007", kind=K.bend, params={"angle": 90.0, "radius": 2.0, "length": 150.0}))
    feats.append(Feature(id="F008", kind=K.bend, params={"angle": 90.0, "radius": 2.0, "length": 150.0},
                         tolerance=Tolerance(plus=0.5, minus=0.5, source="drawing")))
    geo = PartGeometry(
        source_file="sheet.step", bbox=BBox(min=v(0, 0, 0), max=v(250, 150, 27)), volume_mm3=300 * 150 * 2,
        surface_area_mm2=2 * 300 * 150, face_count=40, is_rotational=False, is_sheet_metal=True,
        sheet_thickness_mm=2.0, stock=StockKind.sheet, stock_size_mm=(300.0, 150.0, 2.0), removed_volume_mm3=0.0,
        features=feats)
    part = PartInput(part_number="SHT-300", material=material, quantity=quantity, finish="none",
                     step_path="sheet.step")
    return part, geo


def compound_block():
    """Block with one hole on a 45 degree compound axis."""
    part, geo = bracket()
    feats = list(geo.features) + [
        Feature(id="F009", kind=K.through_hole, axis=v(0, 0.7071, 0.7071), params={"diameter": 5.0, "depth": 25},
                location=v(70, 55, 15))]
    return part, geo.model_copy(update={"features": feats})


def oversize_block():
    part, geo = bracket()
    return part, geo.model_copy(update={"bbox": BBox(min=v(0, 0, 0), max=v(2000, 1100, 500)),
                                        "stock_size_mm": (2010.0, 1110.0, 510.0)})


def test_fixtures_are_valid():
    for make in (bracket, shaft, sheet_bracket, compound_block, oversize_block):
        part, geo = make()
        ids = [f.id for f in geo.features]
        assert len(ids) == len(set(ids))
        assert part.part_number
