"""Engineer tolerances from the part's metadata (what a customer drawing or the
design intent states) applied to the drafted plan.

Each entry is a dict like::

    {"feature": "Shaft bore dia", "nominal": 25.0, "plus": 0.021, "minus": 0.0,
     "unit": "mm", "critical": true, "note": "H7"}

An entry is matched to a drafted characteristic by nominal value and by the kind
of size its name describes (diameter, width, depth, length...). Several drafted
characteristics with the same nominal are told apart by position words in the
name: "thread" takes the one at an end of a turned part, "front"/"rear" the one
nearest the start/end of the main axis. An entry that matches nothing (a bolt
circle, a centre distance, a runout) becomes a characteristic of its own.

Matched or added, the tolerance source is "engineer": the limits are no longer
the shop's default, so the characteristic can be ready.
"""

from __future__ import annotations

import re

from mfgr.model import Characteristic, Confidence, PartGeometry, SamplingRule

from . import gauges

FIT_RE = re.compile(r"^[A-Za-z]{1,2}\d{1,2}$")
FIT_HEAD = re.compile(r"^([A-Za-z]{1,2}\d{1,2})\b")
NOM_TOL = 0.01

# words in the entry name -> words that must appear in the characteristic description
SIZE_WORDS = [
    (("dia", "diameter", "bore", "journal", "spigot", "thread"), ("dia", "thread")),
    (("width", "wide"), ("width",)),
    (("depth", "deep"), ("depth",)),
    (("length", "long"), ("length",)),
    (("height", "thick"), ("height", "thickness")),
    (("pcd", "bolt circle", "pitch", "hole pattern"), ("pcd", "pitch")),
    (("bend angle", "angle"), ("angle",)),
]
GDT_WORDS = ("runout", "flatness", "perpendicular", "parallel", "position", "concentric", "profile",
             "cylindricity", "roundness", "straightness")


def fit_code(note: str | None) -> str | None:
    """'H7' / 'j5' / 'JS9' when the note is an ISO fit designation."""
    if note and FIT_RE.match(note.strip()):
        return note.strip()
    m = FIT_HEAD.match((note or "").strip())  # "H7, reamed"
    if m and not m.group(1).lower().startswith(("a", "m")):
        return m.group(1)
    return None


def _size_words(name: str) -> tuple[str, ...] | None:
    n = name.lower()
    for keys, want in SIZE_WORDS:
        if any(re.search(rf"\b{k}", n) for k in keys):
            return want
    return None


def _axis_pos(geo: PartGeometry, fid: str | None) -> float | None:
    f = next((x for x in geo.features if x.id == fid), None)
    if f is None or f.location is None:
        return None
    s = geo.bbox.size
    i = max(range(3), key=lambda k: s[k])
    return (f.location.x, f.location.y, f.location.z)[i]


POS_WORDS = re.compile(r"\b(thread|front|rear|first|second|left|right|upper|lower|top|bottom|back)\b")


def _kind_of(c: Characteristic) -> str:
    """The description without its feature id ("hole dia", "turned dia")."""
    d = c.description
    if c.feature_id and d.startswith(c.feature_id):
        d = d[len(c.feature_id):]
    return d.strip().lower()


def _pick(entry: dict, cands: list[Characteristic], geo: PartGeometry) -> Characteristic | None:
    if not cands:
        return None
    name = entry.get("feature", "").lower()
    pos = {c.id: _axis_pos(geo, c.feature_id) for c in cands}
    with_pos = [c for c in cands if pos[c.id] is not None]
    if with_pos and "thread" in name:
        s = geo.bbox.size
        i = max(range(3), key=lambda k: s[k])
        lo = (geo.bbox.min.x, geo.bbox.min.y, geo.bbox.min.z)[i]
        hi = (geo.bbox.max.x, geo.bbox.max.y, geo.bbox.max.z)[i]
        return min(with_pos, key=lambda c: min(pos[c.id] - lo, hi - pos[c.id]))
    if with_pos and re.search(r"\b(front|first|left|lower|bottom)\b", name):
        return min(with_pos, key=lambda c: pos[c.id])
    if with_pos and re.search(r"\b(rear|back|second|right|upper|top)\b", name):
        return max(with_pos, key=lambda c: pos[c.id])
    return cands[0]


def apply(chars: list[Characteristic], entries: list[dict], geo: PartGeometry, quantity: int | None,
          critical_half_band: float) -> list[Characteristic]:
    """Returns the characteristics with the entries applied (matched ones updated in
    place, unmatched ones appended with the next ids)."""
    taken: set[str] = set()
    out = list(chars)
    # entries with position words first, so a plain entry does not take their match
    # a thread is the end-most diameter: it goes first, before "front" takes that end
    order = sorted(range(len(entries)), key=lambda k: -1 if "thread" in entries[k].get("feature", "").lower()
                   else 0 if re.search(
        r"\b(thread|front|rear|first|second|left|right|upper|lower|top|bottom|back)\b",
        entries[k].get("feature", "").lower()) else 1)
    for k in order:
        e = entries[k]
        nominal = float(e.get("nominal", 0.0))
        plus, minus = abs(float(e.get("plus", 0.0))), abs(float(e.get("minus", 0.0)))
        note = (e.get("note") or "").strip()
        name = e.get("feature", "")
        fit = fit_code(note)
        is_gdt = any(w in name.lower() or w in note.lower() for w in GDT_WORDS)
        want = None if is_gdt else _size_words(name)
        cands = []
        tm = re.search(r"\bM(\d+(?:\.\d+)?)\s*[xX]\s*(\d+(?:\.\d+)?)(?:-(\w+))?", name)
        if tm and not is_gdt:
            # a tapped hole: the model carries the tap drill; the entry names the thread
            mnom = float(tm.group(1))
            holes = [c for c in out if c.id not in taken and c.feature_id and "hole dia" in c.description.lower()
                     and any(f.id == c.feature_id and abs((f.params.get("tap_drill_for_M") or -1) - mnom) < 1e-6
                             for f in geo.features)]
            if holes:
                for c in holes:
                    taken.add(c.id)
                    desc = f"{c.feature_id} thread {tm.group(0).replace(' ', '')}" + (
                        "" if tm.group(3) else "-6H")
                    dm = re.search(r"(?:full thread|thread depth)\s*([\d.]+)", note, re.I)
                    if dm:
                        desc += f" depth {float(dm.group(1)):g}"  # usable thread length of a blind hole
                    out[out.index(c)] = _confirm(c, desc, 0.0, 0.0, bool(e.get("critical")), note, quantity,
                                                 critical_half_band)
                continue
        if want is not None and nominal > 0:
            for c in out:
                if c.id in taken or abs(c.nominal - nominal) > NOM_TOL:
                    continue
                d = c.description.lower()
                if any(w in d for w in want) and "position" not in d:
                    cands.append(c)
        if not cands and want is not None and nominal > 0:
            # "wall height" is the overall height of a box; "pin bore height above
            # base" is the bore's position from the base datum
            nl = name.lower()
            for c in out:
                if c.id in taken or abs(c.nominal - nominal) > NOM_TOL:
                    continue
                d = c.description.lower()
                if "overall" in d or ("position" in d and re.search(r"\b(above|from|below|height)\b", nl)):
                    cands.append(c)
        c = _pick(e, cands, geo)
        if c is not None:
            taken.add(c.id)
            desc = c.description + (f" {fit}" if fit else "")
            m = re.search(r"\b(M\d+(?:\.\d+)?(?:\s*[xX]\s*\d+(?:\.\d+)?)?(?:-\w+)?)", name)
            if "thread" in name.lower() and m:
                # the turned diameter is a thread: say so, the gauge checks it
                desc = f"{c.feature_id} thread {m.group(1)}"
            out[out.index(c)] = _confirm(c, desc, plus, minus, bool(e.get("critical")), note, quantity,
                                         critical_half_band)
            # the same size on identical features (4 PEM holes, two journals named
            # once) takes the same limits: one dimension on the sheet, one tolerance
            if not POS_WORDS.search(name.lower()) and "thread" not in name.lower():
                kind = _kind_of(c)
                for o in cands:
                    if o.id not in taken and _kind_of(o) == kind:
                        taken.add(o.id)
                        odesc = o.description + (f" {fit}" if fit else "")
                        out[out.index(o)] = _confirm(o, odesc, plus, minus, bool(e.get("critical")), note,
                                                     quantity, critical_half_band)
            continue
        # no drafted characteristic: the engineer's dimension gets its own
        desc = name + (f" {fit}" if fit else "") + (f" ({note})" if note and not fit else "")
        kind = "profile" if is_gdt else ("thread" if "thread" in name.lower() else "outside_size")
        gauge, _ = gauges.select(kind, nominal, (plus + minus) if kind != "thread" else 1.0)
        new = Characteristic(
            id=f"C{len(out) + 1:03d}", feature_id=None, description=desc, nominal=round(nominal, 4),
            plus=round(plus, 4), minus=round(minus, 4), unit=e.get("unit", "mm"), gauge=gauge,
            sampling=SamplingRule(kind="first_last"), operation_seq=None, critical=False,
            confidence=Confidence(score=0.95, ready=True, reasons=[], estimates={"band": round(plus + minus, 4)}))
        out.append(_confirm(new, desc, plus, minus, bool(e.get("critical")), note, quantity, critical_half_band))
    return out


def _confirm(c: Characteristic, desc: str, plus: float, minus: float, critical_flag: bool, note: str,
             quantity: int | None, critical_half_band: float) -> Characteristic:
    reasons = [r for r in c.confidence.reasons if "default general tolerance" not in r]
    critical = critical_flag or (plus + minus) / 2 <= critical_half_band + 1e-12
    sampling = SamplingRule(kind="all") if critical else c.sampling
    if critical:
        reasons = [r for r in reasons if not r.startswith("AQL")]
    if "thread" in desc.lower() and plus == 0 and minus == 0:
        critical = critical_flag
    score = 0.95 if not reasons else c.confidence.score
    return c.model_copy(update={
        "description": desc, "plus": round(plus, 4), "minus": round(minus, 4), "critical": critical,
        "sampling": sampling,
        "confidence": Confidence(score=score, ready=not reasons, reasons=reasons,
                                 estimates={**c.confidence.estimates, "band": round(plus + minus, 4),
                                            "source_engineer": 1.0}),
    })
