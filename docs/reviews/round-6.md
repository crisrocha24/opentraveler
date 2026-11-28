# Drawing review - round 6

Drawing commit: 34b3f11 (code 71d2a42). Linter: checker branch at 506a50b.
Gate per sheet: 0 critical, 0 major, at most 2 minor, on the linter AND on a full-size visual review.

## Verdict

| Sheet | Linter C/M/m | Visual C/M/m | Result |
|---|---|---|---|
| OT-1007 pump hub | 0/0/1 | 0/0/2 | **PASS** |
| OT-1004 spindle shaft | 0/0/1 | 0/0/1 | **PASS** |
| OT-1006 heatsink block | 0/0/2 | 0/2/2 | FAIL (2 inspection-plan majors, coordinator) |
| OT-1002 gearbox housing | 0/9/4 | not run | FAIL (regressed from 6 majors) |
| OT-1005 sheet enclosure | 0/3/2 | not run | FAIL |
| OT-1001 robot elbow bracket | 0/10/3 | not run | FAIL |
| OT-1003 quad motor mount | 0/12/2 | not run | FAIL |
| OT-1008 welded bracket | 0/14/2 | not run | FAIL |

Passing sheets (sample PNGs in the drawing branch at 34b3f11):
- docs/samples/drawing_hero_pump_hub.png
- docs/samples/drawing_hero_spindle_shaft.png

## OT-1007 pump hub - PASS
Fixed this round:
- M8 in SECTION A-A is drawn per ISO 6410, with a thin line at the major diameter.
- The 30° is now an angular dimension from the horizontal centreline to the radial line of the M10 hole, so the angle is no longer in words.

Two minors stand, which is within the gate:
- Ø120, Ø70 and Ø60 h7 are given by leaders on the longitudinal section.
- The FACE GROOVE leader runs diagonally across the section (linter LAY-04, 2 crossings).

## OT-1004 spindle shaft - PASS
Fixed this round:
- The M30 thread has a thin line at the minor diameter.
- The SECTION C-C and D-D centre marks run past the outline.
- All cutting-plane letters are 5 mm.

One minor stands: the Ø30 j5 and 2X FLAT leaders cross the collars, the body and the 80/288 dimensions (linter LAY-04, 13 crossings).

## OT-1006 heatsink block
Unchanged. It is held by two majors that need InspectionPlan rows: the lug Ø3.4 holes have no horizontal location, and the top 40 duplicates the bottom ordinate (C037).

## OT-1002 gearbox housing - regression
The new angular dimension's "45°" is crossed by a hidden line and by a circle (LAY-03 x2). A new arrowhead also touches nothing (LAY-05). These come on top of the round-4 items: 138.076, 139.319, 2x WIDE STEP and the balloon overlaps by the notes.
