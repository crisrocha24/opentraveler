# Drawing review, round 12

Drawing head de3b51e (rebased on origin/main 02c3e18). Linter at ba234a3. Full-size visual review against
ASME Y14.5-2018 / Y14.100. Gate per sheet: 0 critical, 0 major, at most 2 minor, on the linter and on the
visual pass.

## Linter changes made during this round

- 6e51d07: TOL-10/TOL-11 skip a position row on draft datums that the sheet prints as a review note
  (no frame in drawing.json). A confirmed frame that prints a BASIC also given as plus/minus is still TOL-11.
- ba234a3: TOL-12 counts only datum letters that follow a tolerance value inside a frame. A lone `│ A │`
  is a datum feature symbol, not a citation. A letter that an engineer-sourced requirement cites is treated
  as engineer-established, even if the plan's draft datum list marks it draft.

## Verdicts (critical/major/minor)

| Sheet | Linter | Visual | Verdict |
|---|---|---|---|
| pump_hub (OT-1007) | 0/0/1 | 0/0/2 | PASS |
| spindle_shaft (OT-1004) | 0/0/1 | 0/0/1 | PASS |
| robot_elbow_bracket | 0/0/2 | not reviewed | linter pass only |
| heatsink_block | 0/0/2 | not reviewed | linter pass only |
| welded_bracket | 0/0/2 | not reviewed | linter pass only |
| gearbox_housing | 0/1/4 | not reviewed | FAIL (LAY-03 45° crossed by leader) |
| sheet_enclosure | 0/1/2 | not reviewed | FAIL (LAY-07 sheet use 29%) |
| quad_motor_mount | 0/7/2 | not reviewed | FAIL |
| make_bracket | 0/1/0 | not reviewed | FAIL (LAY-07 sheet use 35%) |
| make_plate, make_shaft | pass | not reviewed | linter pass only |

## pump_hub visual minors

1. General note 2 tolerances "FORMED ANGLES" only. This is a machined part, so the 30° angle locating
   the 2X M10 holes has no stated tolerance. Add a machined-angle general tolerance (e.g. ANGLES ±0.5°).
   This note has been the same since round 8; I missed it then.
2. Review notes 5-8 do not name the callout they concern ("THROUGH HOLE", "2X THROUGH HOLE",
   "6X THROUGH HOLE", "SLOT"). Note 8 says SLOT for the feature the sheet calls KEYWAY. Name the callout,
   e.g. "M8X1.25-6H THRU:", "2X M10X1.5-6H:", "6X Ø11:", "KEYWAY:".

Checked and fine: runout frame on the flange face to A, datum A on the Ø25 H7 leader, PCD Ø95 ±0.1 with
no BASIC (draft position row now a note), keyway 28.3 = 25 + 3.3, groove 3.6 = (73.2 - 66)/2, all scaled
sizes consistent at 1:1.

## spindle_shaft visual minor

1. Review note 6 says SLOT for the feature the sheet calls KEYSEAT; name the callout.

Checked and fine: total runout to A-B on both journals with datums A and B on the journal size leaders,
keyseat located by 288 to its centre and dimensioned 21 0/-0.2 from the far side in SECTION C-C, flats
located by 80 and 41 across flats in SECTION D-D.

## Plan-owned note

The plan's datum list still says draft A = largest turned diameter / B = end face on both turned parts,
while the engineer's own rows (spindle A-B journals, pump runout to A on the bore) define them differently.
The sheets follow the engineer. The accuracy plan should carry engineer-defined datums as confirmed.
