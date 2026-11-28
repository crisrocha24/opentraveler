"""STEP loading through XCAF/XDE, with best-effort PMI (semantic GD&T) extraction."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
from OCP.TopoDS import TopoDS_Compound
from OCP.BRep import BRep_Builder

from ._occ import face_list, sub_shapes


def _label_sequence():
    try:  # OCP < 7.8
        from OCP.TDF import TDF_LabelSequence
    except ImportError:  # OCP 7.8+
        from OCP.collections import Sequence_TDF_Label as TDF_LabelSequence
    return TDF_LabelSequence


class StepLoadError(RuntimeError):
    pass


@dataclass
class PmiItem:
    """One semantic PMI entity mapped onto face ids."""

    kind: str  # "dimension" or "geom_tolerance"
    value: float | None
    plus: float | None = None
    minus: float | None = None
    type_name: str = ""
    name: str = ""
    face_ids: list[int] = field(default_factory=list)


@dataclass
class LoadedStep:
    shape: object
    pmi: list[PmiItem]
    pmi_error: str | None = None


def _plain_reader(path: str):
    reader = STEPControl_Reader()
    if reader.ReadFile(path) != IFSelect_RetDone:
        raise StepLoadError("STEP reader could not parse the file")
    reader.TransferRoots()
    shape = reader.OneShape()
    if shape is None or shape.IsNull():
        raise StepLoadError("STEP file contains no shape")
    return shape


def _xcaf_read(path: str):
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    TDF_LabelSequence = _label_sequence()
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.SetColorMode(False)
    reader.SetLayerMode(False)
    try:
        reader.SetGDTMode(True)
    except Exception:
        pass
    if reader.ReadFile(path) != IFSelect_RetDone:
        raise StepLoadError("STEP reader could not parse the file")
    if not reader.Transfer(doc):
        raise StepLoadError("STEP transfer failed")
    stool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    labels = TDF_LabelSequence()
    stool.GetFreeShapes(labels)
    shapes = [_get_shape(stool, labels.Value(i)) for i in range(1, labels.Length() + 1)]
    shapes = [s for s in shapes if s is not None and not s.IsNull()]
    if not shapes:
        raise StepLoadError("STEP file contains no shape")
    if len(shapes) == 1:
        shape = shapes[0]
    else:
        comp = TopoDS_Compound()
        b = BRep_Builder()
        b.MakeCompound(comp)
        for s in shapes:
            b.Add(comp, s)
        shape = comp
    return doc, stool, shape


def _get_shape(stool, label):
    from OCP.XCAFDoc import XCAFDoc_ShapeTool

    try:
        return XCAFDoc_ShapeTool.GetShape_s(label)
    except Exception:
        return stool.GetShape(label)


def load_step(path: str, with_pmi: bool = True) -> LoadedStep:
    """Load a STEP file. Falls back to the plain reader if XCAF fails; never raises on PMI."""
    try:
        doc, stool, shape = _xcaf_read(path)
    except StepLoadError:
        raise
    except Exception as exc:  # XCAF bindings missing or broken: plain geometry only
        return LoadedStep(shape=_plain_reader(path), pmi=[], pmi_error=f"xcaf: {exc}")
    pmi: list[PmiItem] = []
    err = None
    if with_pmi:
        try:
            pmi = _read_pmi(doc, stool, shape)
        except Exception as exc:  # best effort only
            pmi, err = [], f"pmi: {exc}"
    return LoadedStep(shape=shape, pmi=pmi, pmi_error=err)


def load_shape(path: str):
    """Shape with the canonical face numbering (same loader as `analyze`)."""
    return load_step(path, with_pmi=False).shape


# ---------------------------------------------------------------- PMI

def _ref_faces(dtool, stool, label, fmap_index) -> list[int]:
    TDF_LabelSequence = _label_sequence()
    from OCP.XCAFDoc import XCAFDoc_DimTolTool

    first, second = TDF_LabelSequence(), TDF_LabelSequence()
    try:
        XCAFDoc_DimTolTool.GetRefShapeLabel_s(label, first, second)
    except Exception:
        dtool.GetRefShapeLabel(label, first, second)
    ids: list[int] = []
    for seq in (first, second):
        for i in range(1, seq.Length() + 1):
            s = _get_shape(stool, seq.Value(i))
            if s is None or s.IsNull():
                continue
            for fid in fmap_index(s):
                if fid not in ids:
                    ids.append(fid)
    return ids


def _label_name(label) -> str:
    try:
        from OCP.TDataStd import TDataStd_Name

        attr = TDataStd_Name()
        if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
            return attr.Get().ToExtString()
    except Exception:
        pass
    return ""


def _enum_name(v) -> str:
    try:
        return v.name
    except Exception:
        return str(v)


def _read_pmi(doc, stool, shape) -> list[PmiItem]:
    TDF_LabelSequence = _label_sequence()
    from OCP.XCAFDoc import XCAFDoc_DimTolTool, XCAFDoc_Dimension, XCAFDoc_DocumentTool, XCAFDoc_GeomTolerance

    faces = face_list(shape)

    def index_of(s) -> list[int]:
        out = []
        sub_faces = sub_shapes(s, TopAbs_FACE)
        if sub_faces:
            for sf in sub_faces:
                out += [i for i, f in enumerate(faces) if f.IsSame(sf)]
            return out
        for se in sub_shapes(s, TopAbs_EDGE):  # edge reference: both adjacent faces
            for i, f in enumerate(faces):
                if any(e.IsSame(se) for e in sub_shapes(f, TopAbs_EDGE)) and i not in out:
                    out.append(i)
        return out

    dtool = XCAFDoc_DocumentTool.DimTolTool_s(doc.Main())
    items: list[PmiItem] = []

    dims = TDF_LabelSequence()
    dtool.GetDimensionLabels(dims)
    for i in range(1, dims.Length() + 1):
        lab = dims.Value(i)
        attr = XCAFDoc_Dimension()
        if not lab.FindAttribute(XCAFDoc_Dimension.GetID_s(), attr):
            continue
        obj = attr.GetObject()
        item = PmiItem(kind="dimension", value=None, name=_label_name(lab))
        try:
            item.value = float(obj.GetValue())
        except Exception:
            pass
        try:
            item.type_name = _enum_name(obj.GetType())
        except Exception:
            pass
        try:
            if obj.IsDimWithPlusMinusTolerance():
                item.plus = abs(float(obj.GetUpperTolValue()))
                item.minus = abs(float(obj.GetLowerTolValue()))
            elif obj.IsDimWithRange() and item.value is not None:
                item.plus = float(obj.GetUpperBound()) - item.value
                item.minus = item.value - float(obj.GetLowerBound())
        except Exception:
            pass
        try:
            item.face_ids = _ref_faces(dtool, stool, lab, index_of)
        except Exception:
            pass
        items.append(item)

    gts = TDF_LabelSequence()
    dtool.GetGeomToleranceLabels(gts)
    for i in range(1, gts.Length() + 1):
        lab = gts.Value(i)
        attr = XCAFDoc_GeomTolerance()
        if not lab.FindAttribute(XCAFDoc_GeomTolerance.GetID_s(), attr):
            continue
        obj = attr.GetObject()
        item = PmiItem(kind="geom_tolerance", value=None, name=_label_name(lab))
        try:
            item.value = float(obj.GetValue())
        except Exception:
            pass
        try:
            item.type_name = _enum_name(obj.GetType())
        except Exception:
            pass
        try:
            item.face_ids = _ref_faces(dtool, stool, lab, index_of)
        except Exception:
            pass
        items.append(item)
    return items


_THREAD_RE = re.compile(r"\b(M\d+(?:[.,]\d+)?(?:\s*[xX]\s*\d+(?:[.,]\d+)?)?|\d+/\d+-\d+|#\d+-\d+)\b")


def thread_callout(text: str) -> str | None:
    m = _THREAD_RE.search(text or "")
    return m.group(1) if m else None
