# Inch / imperial units mode: plan

Most US job shops quote, program, print and inspect in inches. Today the model is millimetres end to end: `PartGeometry.units` is `Literal["mm"]`, and drawings say "DIMENSIONS ARE IN MILLIMETERS". This page sets out how inch support is added without breaking the rule that numbers come from code and are provably right.

## Principle: one internal unit, converted only at the edges

- **Internal: millimetres, always.** Geometry, routing physics, calibration, Carbon times (minutes) and the stored `Characteristic` values stay in mm. One internal unit means no double conversion and no mixed-unit bugs in the time model.
- **The design unit is a property of the part, not of the user.** A part designed in inches has inch requirements: 1.000 +.001/-.000 is the requirement, not 25.4 +0.0254/-0. So the part carries `units: "in"`, and every characteristic that came from an inch requirement keeps the **exact inch value** beside the mm value.
- **Display converts.** The UI, drawing, traveler, FAI forms and quote show the part's design unit by default, with a per-viewer toggle.

## Conversion rules (implemented in `mfgr.exports.units`)

- 1 in = 25.4 mm exactly.
- Convert **limits**, not ± values.
- Round the upper limit **down** and the lower limit **up** at the display precision. A converted zone is then never wider than the original, so a part accepted on the inch numbers is inside the mm requirement.
- Display precision is 4 decimals in inches and 3 in mm. A zone that rounding would close is an error, never printed.
- Angles are not converted.
- When the design unit is inches and the exact inch requirement is stored, it is shown **as entered** (no round trip through mm). The inward rule applies only to values that originated in the other unit.

## What changes where

| Area | Change | Owner |
|---|---|---|
| model | `PartInput.units: Literal["mm","in"] = "mm"` (optional, the design unit). `Characteristic.source_unit` and `source_nominal/plus/minus` (optional, exact as entered). Internal values stay mm. | model (optional fields, per CONTRACTS) |
| geometry | Read the STEP length unit and report it (`PartGeometry.source_units`), so an inch-modelled part defaults to `units="in"`. Values are still converted to mm on import, as today. | geometry |
| inspection | General tolerances by scheme: an inch decimal-place block (.X ±.030, .XX ±.010, .XXX ±.005, angles ±0.5°) or ISO 2768 m/f for metric. Defaults are computed in the design unit, then stored in mm. Gauge accuracies are stated per unit (a 0.0001 in micrometer, a .001 in caliper). | inspection |
| drawing | Inch drawings: decimal inch with no leading zero (.250), trailing zeros as the tolerance requires (ASME Y14.5 inch conventions), an inch title-block tolerance block, the note "DIMENSIONS ARE IN INCHES". Optional dual dimensioning ([mm]) only if the shop asks for it. | drawing |
| routing | No change: times in minutes. The stock catalog accepts inch sizes (1.000 x 3.000 bar) and converts them. | routing |
| shop config | Envelopes and rapids accepted in inches (**done**: `env_*_in`, `rapid_in_min` in `mfgr.shopio`). | done |
| exports | AS9102 Forms, traveler and stock sizes in inches (**done**: `units="in"`, `?units=in` on the export endpoints). | done |
| web | Units toggle in the header (part default, per-viewer override stored locally); inch inputs accepted in the inspection editor, converted with the exact value stored as the source. | web |
| carbon | Characteristic values and tolerance text in the part's design unit, so the Carbon inspection plan reads like the print. Times unchanged. | carbon |

## Tests that prove it

- A 1.0000 in bore at +.0010/-.0000: the stored mm limits are 25.4000 and 25.4254. The inch display is exactly 1.0000 / 1.0010 (the source value, no drift).
- Every characteristic converted mm → in has `upper_in * 25.4 <= upper_mm` and `lower_in * 25.4 >= lower_mm` (property test over the testbench parts).
- A zone under 0.0001 in raises an error rather than printing a closed zone (done in `tests/test_exports.py`).
- The drawing linter checks the inch decimal conventions on inch sheets.

## Order of work

1. The model's optional fields, and STEP unit detection: geometry and model.
2. The inspection tolerance scheme and source values: inspection.
3. The inch drawing: drawing.
4. The UI toggle and inch editing: web.
5. Carbon tolerance text in the design unit: carbon.

Exports and shop setup already work in inches, so a pilot shop can start with mm drawings and inch travelers and FAI forms.
