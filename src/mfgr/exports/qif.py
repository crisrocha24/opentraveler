"""QIF 3 characteristics export (inspection plan only).

Writes a ``QIFDocument`` (namespace ``http://qifstandards.org/xsd/qif3``) with
FileUnits and the three characteristic layers QIF uses: definitions (the
tolerance), nominals (the target value) and items (the instance on this part,
named with our characteristic id and the drawing balloon). Key characteristics
carry ``KeyCharacteristic``.

Scope and limits (stated, not hidden):
* Characteristics only: no product geometry (QIF Product), no measurement plan
  (QIF Plans) and no feature nominals, because the model holds no feature
  geometry beyond location and axis. A CMM program still needs the CAD.
* Type mapping is by characteristic text: diameters -> Diameter, radii ->
  Radius, degrees -> Angle, threads -> Thread (attribute), everything else ->
  Length. True position / profile defaults are exported as Length with the
  description in the name, since the plan carries no datum reference frame yet.
* The output is checked for well-formedness and structure in the tests. It has
  not been validated against the official QIF 3 XSD in CI (the schema files are
  not vendored); see docs/reviews/panel-round-1.md, gap list.
"""

from __future__ import annotations

import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from mfgr.model import Characteristic, Draft

from ._common import balloons

NS = "http://qifstandards.org/xsd/qif3"
QIF_VERSION = "3.0.0"


def qif_type(c: Characteristic) -> str:
    s = c.description.lower()
    if c.unit == "deg":
        return "Angle"
    if "thread" in s and "depth" not in s:
        return "Thread"
    if "radius" in s or s.startswith("r "):
        return "Radius"
    if " dia" in s or "diameter" in s or s.startswith("dia") or s.startswith("overall dia"):
        return "Diameter"
    return "Length"


def _el(parent, tag, text=None, **attrs):
    e = ET.SubElement(parent, tag, {k: str(v) for k, v in attrs.items()})
    if text is not None:
        e.text = str(text)
    return e


def build_qif(d: Draft) -> ET.Element:
    root = ET.Element("QIFDocument", {"xmlns": NS, "versionQIF": QIF_VERSION})
    ver = _el(root, "Version")
    _el(ver, "ThisInstanceQPId", str(uuid.uuid5(uuid.NAMESPACE_URL, f"mfgr:{d.id}:{d.part.part_number}:"
                                                                     f"{d.part.revision}")))
    head = _el(root, "Header")
    app = _el(head, "Application")
    _el(app, "Name", "OpenTraveler")
    _el(app, "Organization", "OpenTraveler")
    _el(head, "Scope", f"{d.part.part_number} rev {d.part.revision} inspection plan")
    units = _el(root, "FileUnits")
    prim = _el(units, "PrimaryUnits")
    lin = _el(prim, "LinearUnit")
    _el(lin, "SIUnitName", "meter")
    _el(lin, "UnitName", "mm")
    conv = _el(lin, "UnitConversion")
    _el(conv, "Factor", "0.001")
    ang = _el(prim, "AngularUnit")
    _el(ang, "SIUnitName", "radian")
    _el(ang, "UnitName", "degree")
    aconv = _el(ang, "UnitConversion")
    _el(aconv, "Factor", "0.01745329251994")

    chars = _el(root, "Characteristics")
    defs = _el(chars, "CharacteristicDefinitions", n=len(d.inspection.characteristics))
    noms = _el(chars, "CharacteristicNominals", n=len(d.inspection.characteristics))
    items = _el(chars, "CharacteristicItems", n=len(d.inspection.characteristics))
    bl = balloons(d)
    next_id = 1
    for c in d.inspection.characteristics:
        t = qif_type(c)
        did, nid, iid = next_id, next_id + 1, next_id + 2
        next_id += 3
        de = _el(defs, f"{t}CharacteristicDefinition", id=did)
        if t == "Thread":
            # attribute check (go / no-go): no variable tolerance
            _el(de, "ThreadSpecification", c.description)
        else:
            tol = _el(de, "AngularTolerance" if t == "Angle" else "Tolerance")
            _el(tol, "MaxValue", f"{c.plus:.6g}")
            _el(tol, "MinValue", f"{-c.minus:.6g}")
            _el(tol, "DefinedAsLimit", "false")
        ne = _el(noms, f"{t}CharacteristicNominal", id=nid)
        _el(ne, "CharacteristicDefinitionId", did)
        if t != "Thread":
            _el(ne, "TargetValue", f"{c.nominal:.6g}")
        ie = _el(items, f"{t}CharacteristicItem", id=iid)
        b = bl.get(c.id)
        _el(ie, "Name", c.id + (f" (balloon {b[0]})" if b and b[0] is not None else "") + f" {c.description}")
        if c.critical:
            kc = _el(ie, "KeyCharacteristic")
            _el(kc, "Designator", "KC")
        _el(ie, "CharacteristicNominalId", nid)
    root.set("idMax", str(next_id - 1))
    return root


def write_qif(d: Draft, path: str | Path) -> Path:
    root = build_qif(d)
    ET.indent(root)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode").encode("utf-8"))
    return p
