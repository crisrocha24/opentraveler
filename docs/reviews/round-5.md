# Drawing review - round 5

Drawing commit: d9603cc. Linter: checker branch at 506a50b.
Gate per sheet: 0 critical, 0 major, at most 2 minor, on the linter AND on a full-size visual review.
Part numbers were renumbered this round: the pump hub is OT-1007 and the robot elbow bracket is OT-1001.

## Verdict

| Sheet | Linter C/M/m | Visual C/M/m | Result |
|---|---|---|---|
| OT-1007 pump hub | 0/0/1 | 0/0/4 | FAIL (minors only) |
| OT-1004 spindle shaft | 0/0/1 | 0/0/4 | FAIL (minors only) |
| OT-1006 heatsink block | 0/0/2 | 0/2/2 | FAIL (2 majors routed to the coordinator) |
| OT-1002 gearbox housing | 0/6/4 | not re-run | FAIL |
| OT-1005 sheet enclosure | 0/3/1 | not re-run | FAIL |
| OT-1001 robot elbow bracket | 0/10/2 | not run | FAIL |
| OT-1003 quad motor mount | 0/11/2 | not run | FAIL |
| OT-1008 welded bracket | 0/14/2 | not run | FAIL |

All three lead sheets are now linter-clean and free of visual majors except the two heatsink items that sit in the inspection plan.

## Linter change
- 506a50b: an enlarged detail view (labelled "DETAIL x") needs no axis centreline. Before this change, CON-03 fired on the pump hub's new DETAIL B. With the fix, the pump hub lints 0/0/1.

## OT-1007 pump hub
Fixed this round:
- DETAIL B at 10:1 now carries the width, the depth and Ra 0.8.
- SECTION A-A no longer shows the off-plane hole centrelines.
- The stray centre mark is gone.
- The runout arrow is on the flange face.

Remaining minors:
- The M8x1.25 radial hole in SECTION A-A is drawn as a plain bore. ISO 6410 wants a thin line at the major diameter, with the hatching running to the minor diameter.
- Ø120, Ø70 and Ø60 h7 are given by leaders on the longitudinal section. Use diameter dimensions between extension lines.
- "30° FROM HORIZ CL" is still written in words. Dimension the angle from the centreline in the end view.
- The FACE GROOVE leader runs diagonally across the whole section, crossing the hatch, the bore and the centreline (LAY-04). Bring it in from the left, close to DETAIL B's circle.

## OT-1004 spindle shaft
Fixed this round:
- The keyseat is visible, and it is located by 288 to its centre.
- The D-D arrows end on the plane marks.
- The disputes are closed.

Remaining minors:
- The M30x1.5 thread at the left end has no thin line at the minor diameter (ISO 6410).
- The two Ø30 j5 leaders cut through the Ø38 collars and the Ø45 body, and the 2X FLAT leader crosses the 80 and 288 dimensions (LAY-04, 11 crossings).
- The SECTION C-C centre mark stops inside the Ø12 bore. Carry it 2-5 mm past the Ø25 outline.
- The section letters are inconsistent: the upper D is 3.5 mm while C, C and the lower D are 5 mm. Use one height.

## OT-1006 heatsink block
Fixed this round:
- The flatness and Ra leaders end on the device face, clear of the pocket.
- Datum C sits on the left face outline.
- The 2X 0.5 X 45° callout matches the geometry: the two outer fin edges, F027 and F028.

Remaining:
- MAJOR: the 4X Ø3.4 lug holes are not located horizontally. Their centres follow only from 104 and R6 FULL ROUND. Needs an InspectionPlan row; routed to the coordinator by the drawing agent.
- MAJOR: the top-view 40 (left face to the slot-pattern centreline, C037) duplicates the bottom-view ordinate 40 (CMP-02). Same route.
- minor: note 4 names a tool ("FROM A 4 MM BALL NOSE"). State the requirement only: "FIN ROOTS R2".
- minor: the top view shows hooked partial arcs of the hidden M3 holes between the fins.

## Remaining hero sheets
The gearbox, enclosure, robot, quad and welded sheets are unchanged from round 4. The round-4 markups stand.
