# Drawing review - round 7 (re-gate)

Drawing commit: 00fd0f9 (code 35d027d). Linter: checker branch at 506a50b.
Scope: re-gate of the pump hub and the spindle after the coordinator's two changes (the pump runout leader and the spindle keyseat location).

## Verdict

| Sheet | Linter C/M/m | Visual C/M/m | Result |
|---|---|---|---|
| OT-1007 pump hub | 0/0/1 | 0/0/3 | FAIL (regressed from the round-6 pass) |
| OT-1004 spindle shaft | 0/0/1 | 0/0/2 | **PASS** |
| OT-1006 heatsink block | 0/0/2 | unchanged | FAIL (2 inspection-plan majors) |
| OT-1002 gearbox housing | 0/6/4 | - | FAIL (the round-6 regression is gone) |
| enclosure / robot / quad / welded | 0/3/1, 0/10/2, 0/11/2, 0/14/2 | - | FAIL |

Passing sample: docs/samples/drawing_hero_spindle_shaft.png at 00fd0f9.

## OT-1007 pump hub
The runout frame now has a leader. That leader crosses the 44 dimension's left extension line (sheet x 54, y 128-133). It runs alongside the 44 arrowhead, then turns down and ends with an arrowhead pointing along the flange face's short extension line (x 58), instead of meeting it at an angle. At full size it reads as part of the 44 dimension. The intent, the flange face, is right, but the attachment is not readable.

New minor: the runout leader crosses the 44 extension line and ends parallel to the face's extension line. Fix: carry the flange-face extension line above the 44 dimension. Then either attach the frame directly to it, or bring the leader in at 30-60° so it does not cross the 44 extension line.

The round-6 minors stand: the Ø leaders on the section and the long groove leader. The total is 3, against a gate of 2.

## OT-1004 spindle shaft - PASS
- The keyseat has its own centreline at x 341. The 288 dimension and the C-C cutting plane both sit on it. Accepted.
- The Ø25 h6 leader lands on the journal, clear of the keyseat. Accepted.
- New minor: the 2.5 X 45° leader now comes up from below, through the Ø30 journal and across the 22.5 extension line. Bring it in from above or from the right, as before.
- The minor from round 6 stands: the Ø30 j5 and FLAT leaders cross the collars, the body and the dimensions (LAY-04, 12 crossings).
- Visual total is 2 minors, so the sheet passes.

## Round 8 re-gate (8887cd7, pump hub only)

The flange-face extension line now runs up past the 44 dimension. The runout frame's leader meets it above the 44 at about 45 degrees, from the upper right, and crosses nothing. The 44 dimension line crosses that extension line, which is normal practice.

| Sheet | Linter C/M/m | Visual C/M/m | Result |
|---|---|---|---|
| OT-1007 pump hub | 0/0/1 | 0/0/2 | **PASS** |
| OT-1004 spindle shaft | 0/0/1 | 0/0/2 (sample byte-identical to 00fd0f9) | **PASS** |

The two minors that stand on the pump hub are the Ø leaders on the section and the long groove leader.
Passing samples at 8887cd7: docs/samples/drawing_hero_pump_hub.png and docs/samples/drawing_hero_spindle_shaft.png.
