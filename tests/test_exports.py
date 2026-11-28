"""Exports: AS9102 forms, traveler PDF, QIF 3, quote; inch conversion rules."""

import csv
import xml.etree.ElementTree as ET

import pytest

from mfgr.exports import as9102, export_all, qif, quote, traveler
from mfgr.exports import units as U
from mfgr.model import (BBox, Characteristic, Confidence, Draft, DraftStatus, Drawing, DrawingDimension,
                        InspectionPlan, Operation, PartGeometry, PartInput, Routing, SamplingRule, ShopConfig,
                        StockKind, Vec3, WorkCenter)


def conf(ready=True, *reasons):
    return Confidence(score=0.95 if ready else 0.3, ready=ready, reasons=list(reasons))


def wc(i, kind, proc, lab=40.0, mach=60.0):
    return WorkCenter(id=i, name=f"{i} name", process_id=proc, process_name=proc, kind=kind,
                      max_envelope_mm=(800, 500, 500), labor_rate_per_hr=lab, machine_rate_per_hr=mach,
                      default_setup_min=30)


SHOP = ShopConfig(name="t", work_centers=[wc("SAW-01", "saw", "P-SAW"), wc("VMC-01", "mill_3ax", "P-MILL"),
                                          wc("OSP-ANOD", "outside", "P-ANOD", 0, 0), wc("INSP-01", "inspect", "P-INSP")],
                  materials=[])


def char(cid, desc, nom, plus, minus, gauge="caliper", seq=20, critical=False, unit="mm", ready=True):
    return Characteristic(id=cid, feature_id="F001", description=desc, nominal=nom, plus=plus, minus=minus,
                          unit=unit, gauge=gauge, sampling=SamplingRule(kind="all" if critical else "first_last"),
                          operation_seq=seq, critical=critical,
                          confidence=conf(ready) if ready else conf(False, "default general tolerance; engineer must confirm"))


def make_draft(status=DraftStatus.approved, qty=25):
    geo = PartGeometry(source_file="p.step", bbox=BBox(min=Vec3(x=0, y=0, z=0), max=Vec3(x=100, y=50, z=20)),
                       volume_mm3=1, surface_area_mm2=1, face_count=10, is_rotational=False, is_sheet_metal=False,
                       stock=StockKind.plate, stock_size_mm=(105, 55, 25), removed_volume_mm3=1, features=[])
    ops = [
        Operation(seq=10, work_center_id="SAW-01", process_id="P-SAW", description="Saw", setup_min=10,
                  run_min_per_part=1.5, machine_min_per_part=1.2, confidence=conf()),
        Operation(seq=20, work_center_id="VMC-01", process_id="P-MILL", description="Mill op 1", setup_min=60,
                  run_min_per_part=2.0, machine_min_per_part=8.0, inspection_characteristic_ids=["C001", "C002"],
                  confidence=conf(False, "no history for this work center")),
        Operation(seq=30, work_center_id="OSP-ANOD", process_id="P-ANOD", description="Outside processing: anodize",
                  setup_min=0, run_min_per_part=0, machine_min_per_part=0, confidence=conf()),
        Operation(seq=40, work_center_id="INSP-01", process_id="P-INSP", description="Final inspection",
                  setup_min=15, run_min_per_part=5, machine_min_per_part=0, confidence=conf()),
    ]
    chars = [
        char("C001", "F001 hole dia 30.00", 30.0, 0.021, 0.0, gauge="bore gauge", critical=True),
        char("C002", "F002 pocket width", 12.0, 0.15, 0.15, ready=False),
        char("C003", "F003 thread M6x1", 6.0, 0.0, 0.0, gauge="thread gauge"),
        char("C004", "F004 bend angle 90 deg", 90.0, 1.0, 1.0, gauge="protractor", unit="deg", seq=None),
    ]
    dims = [DrawingDimension(characteristic_id="C001", view="front", text="Ø30 H7", balloon=4),
            DrawingDimension(characteristic_id="C002", view="top", text="12", balloon=7)]
    drw = Drawing(part_number="P-1", revision="B", views=["front", "top"], dimensions=dims, svg_path="d.svg",
                  pdf_path="d.pdf", dxf_path="d.dxf", confidence=conf())
    approved = status in (DraftStatus.approved, DraftStatus.released)
    return Draft(id="d1", part=PartInput(part_number="P-1", revision="B", description="Test bracket",
                                         material="6061-T6 per AMS 4027", quantity=qty,
                                         finish="Clear anodize, MIL-A-8625 Type II Class 1", step_path="p.step"),
                 geometry=geo, routing=Routing(part_number="P-1", revision="B", operations=ops),
                 inspection=InspectionPlan(part_number="P-1", revision="B", characteristics=chars), drawing=drw,
                 status=status, approved_by="j.engineer" if approved else None,
                 approved_at="2026-11-27T10:00:00Z" if approved else None)


# ---------- units ----------

def test_inch_limits_round_inward_never_loosen():
    c = char("C001", "hole dia", 30.0, 0.021, 0.0)
    r = U.requirement(c, "in")
    assert r.unit == "in" and r.decimals == 4
    # 30.021 mm = 1.181929 in -> floor 1.1819; 30.000 mm = 1.181102 in -> ceil 1.1812
    assert (r.upper, r.lower) == (1.1819, 1.1812)
    assert r.upper * 25.4 <= 30.021 + 1e-9 and r.lower * 25.4 >= 30.0 - 1e-9


def test_inch_zone_that_closes_is_an_error():
    c = char("C009", "tiny", 10.0, 0.001, 0.0)
    with pytest.raises(U.UnitsError):
        U.requirement(c, "in")


def test_mm_text_and_angles_not_converted():
    assert U.requirement(char("C1", "x", 12.0, 0.15, 0.15), "mm").text() == "12.000 ±0.150 mm"
    assert U.requirement(char("C1", "x", 30.0, 0.021, 0.0), "mm").text() == "30.000 +0.021/-0.000 mm"
    a = U.requirement(char("C4", "bend", 90.0, 1.0, 1.0, unit="deg"), "in")
    assert a.unit == "deg" and a.text() == "90.00 ±1.00°"
    t = U.requirement(char("C3", "thread M6x1", 6.0, 0, 0, gauge="thread gauge"), "in")
    assert t.attribute and t.text() == "GO / NO-GO"


# ---------- AS9102 ----------

def test_as9102_forms_content():
    d = make_draft()
    f = as9102.build_forms(d, SHOP, content_sha256="ab" * 32)
    f1 = dict(f.form1)
    assert f1["1. Part Number"] == "P-1" and f1["5. Part Revision Level"] == "B"
    assert f1["6. Drawing Number"] == "P-1" and "abababababab" in f1["9. Manufacturing Process Reference"]
    assert f.approved and "j.engineer" in f1["Engineering approval of the plan"]
    # Form 2: material spec + one special process with its spec parsed from the finish
    assert f.form2[0][0].startswith("6061-T6") and "AMS 4027" in f.form2[0][1]
    assert f.form2[1][0] == "Outside processing: anodize" and "MIL-A-8625" in f.form2[1][1]
    # Form 3: one row per characteristic, balloon numbers, key designator, requirement
    assert [r[0] for r in f.form3] == ["4", "7", "C003", "C004"]
    assert f.form3[0][2] == "Key" and f.form3[0][3] == "30.000 +0.021/-0.000 mm"
    assert f.form3[0][1] == "front view, balloon 4"
    assert f.form3[2][1] == "not on the drawing"
    assert any("C003 is not dimensioned" in w for w in f.warnings)
    assert f.form3[1][-1].startswith("flagged")


def test_as9102_results_judged_against_limits():
    d = make_draft()
    f = as9102.build_forms(d, SHOP, results={"C001": 30.012, "C002": 12.2, "C003": "go"})
    st = {r[14]: r[15] for r in f.form3}
    assert st["C001"] == "accept" and st["C002"] == "REJECT" and st["C003"] == "accept"


def test_as9102_unapproved_draft_is_stamped():
    f = as9102.build_forms(make_draft(DraftStatus.in_review), SHOP)
    assert not f.approved and "NOT APPROVED" in f.stamp and f.warnings[0] == f.stamp


def test_as9102_inch_mode():
    f = as9102.build_forms(make_draft(), SHOP, units="in")
    assert f.form3[0][3] == "1.1812 +0.0007/-0.0000 in"
    assert f.form3[0][8:11] == ["1.1812", "1.1819", "in"]


def test_as9102_csv_and_xlsx(tmp_path):
    f = as9102.build_forms(make_draft(), SHOP)
    paths = as9102.write_csv(f, tmp_path / "fai")
    rows = list(csv.reader(paths[2].open(encoding="utf-8")))
    assert rows[0][:4] == list(as9102.FORM3_COLUMNS[:4]) and len(rows) == 5
    from openpyxl import load_workbook

    p = as9102.write_xlsx(f, tmp_path / "fai.xlsx")
    wb = load_workbook(p)
    assert wb.sheetnames[:3] == ["Form 1", "Form 2", "Form 3"]
    vals = [c.value for c in wb["Form 3"]["A"]]
    assert "4" in vals and "C004" in vals


# ---------- traveler ----------

def test_traveler_rows_and_pdf(tmp_path):
    d = make_draft()
    rows = traveler.traveler_rows(d, SHOP)
    assert [r[0] for r in rows] == ["10", "20", "30", "40"]
    # lot hours: (60 + 25 * max(2, 8)) / 60 = 4.33
    assert rows[1][5] == "4.33" and rows[1][6] == "4, 7"
    assert "OUTSIDE: PO required" in rows[2][2]
    p = traveler.write_traveler(d, tmp_path / "t.pdf", SHOP, units="in", content_sha256="cd" * 32)
    data = p.read_bytes()
    assert data[:5] == b"%PDF-" and len(data) > 2000


def test_traveler_lot_hours_unknown_qty():
    assert traveler.lot_hours(10, 1, 2, None) is None
    d = make_draft(qty=None)  # type: ignore[arg-type]
    assert traveler.traveler_rows(d, SHOP)[0][5] == "-"


def test_traveler_unapproved_renders(tmp_path):
    p = traveler.write_traveler(make_draft(DraftStatus.drafted), tmp_path / "t.pdf", SHOP)
    assert p.read_bytes()[:5] == b"%PDF-"


# ---------- QIF ----------

def test_qif_structure(tmp_path):
    p = qif.write_qif(make_draft(), tmp_path / "p.qif")
    root = ET.parse(p).getroot()
    ns = {"q": qif.NS}
    assert root.tag == f"{{{qif.NS}}}QIFDocument" and root.get("versionQIF") == "3.0.0"
    items = root.find("q:Characteristics/q:CharacteristicItems", ns)
    assert items is not None and items.get("n") == "4"
    tags = [e.tag.split("}")[1] for e in items]
    assert tags == ["DiameterCharacteristicItem", "LengthCharacteristicItem", "ThreadCharacteristicItem",
                    "AngleCharacteristicItem"]
    first = items[0]
    assert first.find("q:KeyCharacteristic", ns) is not None
    nom_id = first.find("q:CharacteristicNominalId", ns).text
    nom = root.find(f"q:Characteristics/q:CharacteristicNominals/*[@id='{nom_id}']", ns)
    assert nom.find("q:TargetValue", ns).text == "30"
    ids = [int(e.get("id")) for e in root.iter() if e.get("id")]
    assert len(ids) == len(set(ids)) == 12 and root.get("idMax") == "12"


# ---------- quote ----------

def test_quote_costs():
    rows = quote.quote_rows(make_draft(), SHOP, quantities=(1, 10))
    mill = next(r for r in rows if r["seq"] == 20)
    # setup 60 min * (40 + 60)/h = 100; run 2/60*40 + 8/60*60 = 9.333
    assert mill["setup_cost"] == 100.0 and mill["run_cost_per_part"] == 9.33
    assert mill["per_part_1"] == 109.33 and mill["per_part_10"] == 19.33
    assert mill["note"].startswith("time not confirmed")
    osp = next(r for r in rows if r["seq"] == 30)
    assert osp["per_part_1"] is None and "supplier" in osp["note"]
    assert rows[-1]["description"].startswith("TOTAL") and "material not priced" in rows[-1]["note"]


def test_export_all(tmp_path):
    res = export_all(make_draft(), tmp_path, SHOP, "mm")
    assert set(res) == {"fai_xlsx", "fai_csv", "traveler", "qif", "quote"}
    assert all(p.is_file() for ps in res.values() for p in ps)


# ---------- print control (G048) ----------

def test_traveler_control_text_print_and_superseded():
    from mfgr.exports import PrintInfo

    d = make_draft()
    ctl = traveler.control_text(d, PrintInfo("j.lead", "2026-11-28T09:00:00Z"), "ef" * 32)
    assert ctl["approved"] and ctl["watermark"] is None
    assert ctl["footer"].endswith("printed 2026-11-28T09:00:00Z by j.lead") and "efefefefefef" in ctl["footer"]
    ctl = traveler.control_text(d, PrintInfo("j.lead", "t", superseded_by="d1-r2"))
    assert ctl["watermark"] == "SUPERSEDED" and ctl["stamp"].startswith("SUPERSEDED by d1-r2 - DO NOT USE")
    # superseded wins over not approved
    ctl = traveler.control_text(make_draft(DraftStatus.in_review), PrintInfo(superseded_by="d1-r2"))
    assert ctl["watermark"] == "SUPERSEDED"
    assert traveler.control_text(make_draft(DraftStatus.drafted))["watermark"] == "NOT APPROVED"


def test_traveler_superseded_pdf_renders(tmp_path):
    from mfgr.exports import PrintInfo

    p = traveler.write_traveler(make_draft(), tmp_path / "t.pdf", SHOP,
                                printed=PrintInfo("j.lead", "t", superseded_by="d1-r2"))
    assert p.read_bytes()[:5] == b"%PDF-"


def test_as9102_print_row_and_superseded():
    from mfgr.exports import PrintInfo

    f = as9102.build_forms(make_draft(), SHOP, printed=PrintInfo("q.insp", "2026-11-28T09:00:00Z"))
    assert dict(f.form1)["Exported"] == "printed 2026-11-28T09:00:00Z by q.insp" and f.approved
    f = as9102.build_forms(make_draft(), SHOP, printed=PrintInfo("q.insp", "t", superseded_by="d1-r2"))
    assert not f.approved and f.warnings[0] == "SUPERSEDED by d1-r2 - DO NOT USE"
    assert f.stamp.startswith("SUPERSEDED")
