"""Canonical data model. Every module reads and writes these types; nothing else
crosses module boundaries. Units: mm, minutes, kg. IDs are stable strings so a
characteristic keeps the same id on the drawing, the inspection plan and in Carbon.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


# ---------- geometry ----------

class Vec3(BaseModel):
    x: float
    y: float
    z: float


class BBox(BaseModel):
    min: Vec3
    max: Vec3

    @property
    def size(self) -> tuple[float, float, float]:
        return (self.max.x - self.min.x, self.max.y - self.min.y, self.max.z - self.min.z)


class FeatureKind(str, Enum):
    through_hole = "through_hole"
    blind_hole = "blind_hole"
    threaded_hole = "threaded_hole"
    counterbore = "counterbore"
    pocket = "pocket"
    slot = "slot"
    step = "step"
    planar_face = "planar_face"
    outer_profile = "outer_profile"
    turned_diameter = "turned_diameter"
    chamfer = "chamfer"
    fillet = "fillet"
    bend = "bend"


class Tolerance(BaseModel):
    plus: float
    minus: float  # positive number, applied as nominal - minus
    source: Literal["pmi", "drawing", "default", "engineer"] = "default"


class Feature(BaseModel):
    id: str  # "F001"
    kind: FeatureKind
    face_ids: list[int] = Field(default_factory=list)  # B-rep face indices, shared with the viewer
    params: dict[str, float] = Field(default_factory=dict)  # diameter, depth, width, length, radius, angle...
    axis: Vec3 | None = None  # access direction (for holes/pockets) — drives setups
    location: Vec3 | None = None
    tolerance: Tolerance | None = None


class PmiAnnotation(BaseModel):
    """One semantic PMI entity read from the model (AP242 / XCAF): a dimension, a
    geometric tolerance or a datum. Values in mm or degrees."""

    kind: Literal["dimension", "geometric_tolerance", "datum"]
    type: str = ""  # XCAF type without prefix: "Size_Diameter", "Location_LinearDistance", "Position", ...
    name: str = ""  # datum letter, or the PMI label name
    value: float | None = None  # nominal (dimension) or tolerance zone (geometric tolerance)
    plus: float | None = None  # dimension upper deviation (positive)
    minus: float | None = None  # dimension lower deviation (positive, applied as value - minus)
    unit: Literal["mm", "deg"] = "mm"
    zone: str | None = None  # "diameter" for a cylindrical tolerance zone
    datums: list[str] = Field(default_factory=list)  # datum letters a geometric tolerance refers to
    face_ids: list[int] = Field(default_factory=list)
    feature_ids: list[str] = Field(default_factory=list)  # features whose faces the PMI references


class StockKind(str, Enum):
    plate = "plate"
    bar_round = "bar_round"
    bar_rect = "bar_rect"
    sheet = "sheet"


class PartGeometry(BaseModel):
    source_file: str
    units: Literal["mm"] = "mm"
    bbox: BBox
    volume_mm3: float
    surface_area_mm2: float
    face_count: int
    is_rotational: bool
    is_sheet_metal: bool
    sheet_thickness_mm: float | None = None
    stock: StockKind
    stock_size_mm: tuple[float, float, float]
    removed_volume_mm3: float
    features: list[Feature]
    has_pmi: bool = False
    glb_path: str | None = None  # tessellation for the viewer
    pmi: list[PmiAnnotation] = Field(default_factory=list)  # semantic PMI, when the model carries it
    bodies: int = 1  # solid bodies in the file (more than one: a weldment or an assembly)
    warnings: list[str] = Field(default_factory=list)  # geometry problems every downstream line must flag


# ---------- part / shop ----------

class PartInput(BaseModel):
    part_number: str
    revision: str = "A"
    description: str = ""
    material: str | None = None  # None -> the draft must ask
    quantity: int | None = None  # typical lot size; None -> ask
    finish: str | None = None
    step_path: str


class WorkCenter(BaseModel):
    id: str  # Carbon workCenter id or our code
    name: str
    process_id: str  # Carbon process id
    process_name: str
    kind: Literal["saw", "mill_3ax", "mill_5ax", "lathe", "laser", "brake", "weld", "deburr",
                  "finish", "inspect", "cmm", "pack", "outside"]
    max_envelope_mm: tuple[float, float, float]
    labor_rate_per_hr: float
    machine_rate_per_hr: float
    default_setup_min: float
    # optional per-machine time-model data (spindle_kw, tool_change_min, load_unload_min,
    # fixture_min, tool_load_min, prove_out_min, rapid_mm_min, mrr_factor, overhead_rate_per_hr).
    # Set by mfgr.shopio from the shop's CSV; None = the routing module's defaults.
    physics: dict[str, float] | None = None


class Material(BaseModel):
    code: str
    name: str
    density_g_cm3: float
    machinability: float  # 1.0 = 6061-T6 baseline; lower = harder
    mrr_cm3_per_min_baseline: float = 30.0


class ShopConfig(BaseModel):
    name: str
    work_centers: list[WorkCenter]
    materials: list[Material]
    rules: list[str] = Field(default_factory=list)  # ids of enabled shop rules


# ---------- drafts ----------

class Confidence(BaseModel):
    score: float  # 0..1, calibrated
    ready: bool  # score above the proven threshold AND all checks passed
    reasons: list[str] = Field(default_factory=list)  # why flagged, human readable
    estimates: dict[str, float] = Field(default_factory=dict)  # e.g. physics/model/nearest times


class Operation(BaseModel):
    seq: int  # 10, 20, 30 ...
    work_center_id: str
    process_id: str
    description: str
    setup_min: float
    run_min_per_part: float  # labor-run per part
    machine_min_per_part: float
    feature_ids: list[str] = Field(default_factory=list)
    inspection_characteristic_ids: list[str] = Field(default_factory=list)
    confidence: Confidence


class Routing(BaseModel):
    part_number: str
    revision: str
    operations: list[Operation]
    questions: list[str] = Field(default_factory=list)  # missing info the engineer must answer


class SamplingRule(BaseModel):
    kind: Literal["all", "first_last", "every_n", "aql"]
    n: int | None = None
    aql: float | None = None


class Characteristic(BaseModel):
    id: str  # "C001" — same id on drawing balloon, plan row, Carbon characteristic
    feature_id: str | None = None
    description: str  # "Hole dia 10.00"
    nominal: float
    plus: float
    minus: float
    unit: Literal["mm", "deg"] = "mm"
    gauge: str  # "caliper", "pin gauge", "bore gauge", "CMM", "height gauge", "thread gauge"
    sampling: SamplingRule
    operation_seq: int | None = None
    critical: bool = False
    confidence: Confidence
    feature_ids: list[str] = Field(default_factory=list)  # every feature it covers (a 4X pattern lists all 4)
    source: Literal["pmi", "drawing", "default", "engineer"] | None = None  # where the tolerance came from


class InspectionPlan(BaseModel):
    part_number: str
    revision: str
    characteristics: list[Characteristic]


class DrawingDimension(BaseModel):
    characteristic_id: str | None
    view: str
    text: str
    balloon: int | None = None


class Drawing(BaseModel):
    part_number: str
    revision: str
    sheet: Literal["A3", "A4", "B", "C"] = "A3"
    views: list[str]  # "front", "top", "right", "iso", "section_A"
    dimensions: list[DrawingDimension]
    svg_path: str
    pdf_path: str
    dxf_path: str
    checks: dict[str, bool] = Field(default_factory=dict)  # e.g. all_characteristics_dimensioned
    confidence: Confidence


class DraftStatus(str, Enum):
    drafted = "drafted"
    in_review = "in_review"
    approved = "approved"
    releasing = "releasing"
    released = "released"
    failed = "failed"


class Draft(BaseModel):
    id: str
    part: PartInput
    geometry: PartGeometry
    routing: Routing
    inspection: InspectionPlan
    drawing: Drawing
    status: DraftStatus = DraftStatus.drafted
    approved_by: str | None = None
    approved_at: str | None = None
    edits: list[dict] = Field(default_factory=list)  # every reviewer edit, kept as training data


class ReleaseResult(BaseModel):
    draft_id: str
    ok: bool
    carbon_item_id: str | None = None
    carbon_make_method_id: str | None = None
    carbon_operation_ids: list[str] = Field(default_factory=list)
    carbon_inspection_plan_id: str | None = None
    calls: int = 0
    error: str | None = None
    readback_diff: list[str] = Field(default_factory=list)  # empty == Carbon matches the draft exactly
    # Carbon master-data differences (never written) and release flags left for people
    # (e.g. outside processing with no supplier, unmapped stock material).
    warnings: list[str] = Field(default_factory=list)
