# Expert panel, round 3: end-to-end walk of origin/main a16fcec

Panel: manufacturing engineer, quality manager (AS9100/AS9102), CNC programmer and
machinist, drafter and GD&T checker, ERP admin (Carbon), shop owner, production planner
and estimator, IT/security and ITAR lead, rapid-prototype team lead.

## Method

- **The tool.** All eight hero parts were run on the test machine, two ways.
  - **(A) As a user:** `POST /parts` with only the fields the upload form has (part
    number, revision, description, material, quantity, finish), then flags, then the four
    exports in inches.
  - **(B) With the print:** `pipeline.part_from_meta` on the part's `.meta.json`
    (tolerances, DRFs, notes), which is the only path that carries print requirements.
  - All 32 exports returned 200. Drafting took 6 to 62 s per part.
- **The README, the site preview and every `docs/*.md`.** The site was read as rendered
  pages, including the Starlight docs it serves.
- **Carbon.** The self-hosted test instance was read directly: item, make methods,
  operations, work centers, the stock line, item files and the approval record for
  OT-1001.

## Flag classification (path B, with the print)

Every flag was put in one of three classes:
- **(a)** a real engineer decision;
- **(b)** a false flag;
- **(c)** a duplicate, or a draft-level condition repeated on every line.

A line counts as (a) if any one of its reasons is (a).

| Part | Flags (A / B) | (a) | (b) | (c) | Worst offenders (reason count, path B) |
|---|---|---|---|---|---|
| OT-1001 robot elbow bracket | 35 / 30 | 5 | 0 | 25 | general tolerance 20, no shop history 7, plus/minus location 5 |
| OT-1002 gearbox housing | 75 / 71 | 6 | 9 | 56 | general tolerance 56, plus/minus location 38, finish fragments 16 |
| OT-1003 quad motor mount | 45 / 43 | 12 | 0 | 31 | general tolerance 29, plus/minus location 14, no shop history 9 |
| OT-1004 spindle shaft | 44 / 41 | 6 | 8 | 27 | general tolerance 27, finish fragments 14, no shop history 7 |
| OT-1005 sheet enclosure | 63 / 60 | 3 | 8 | 49 | general tolerance 48, plus/minus location 35, finish fragments 12 |
| OT-1006 heatsink | 40 / 41 | 7 | 0 | 34 | general tolerance 27, plus/minus location 13, no shop history 7 |
| OT-1007 pump hub | 38 / 27 | 4 | 10 | 13 | general tolerance 15, finish fragment 9, no shop history 9 |
| OT-1008 welded bracket | 46 / 37 | 10 | 11 | 16 | weldment notice 30, general tolerance 21, finish 10 |
| **Total** | **386 / 350** | **53** | **46** | **251** | |

About 15 % of the flags an engineer sees are decisions. The rest is noise from five
sources:

1. **"default general tolerance; engineer must confirm": 243 lines (c).** It appears on
   every untoleranced dimension, including lines that say "untoleranced, per general
   note". One decision covers all of them: is the title-block general tolerance right?
   Make that one draft-level flag (the drawing's general-tolerance block). Mark the lines
   it governs ready, with the reason "general tolerance (confirmed at draft level)".
2. **"located by plus/minus dimensions ... the print gives no datum reference frame":
   113 lines (c).** It is a single decision ("set the DRF") repeated on every location
   line. Make it one flag on the DRF.
3. **"no shop history supplied; times are physics/standard data only": 63 lines (c).** A
   first-time user always sees this on every op. Raise it once per draft. On a line it
   should drop the score but not raise a flag of its own.
4. **"material unknown; times use a ... placeholder": 30 lines (c).** It repeats the
   material question on every op. Answering the question clears it, so the question
   alone is enough.
5. **Finish split into fragments: 46 lines (b), plus 8 false questions.** The finish
   string is split on commas and semicolons, and each fragment becomes a finish that is
   "not routed". Examples:
   - "Machined faces as machined" and "cast surfaces primed" (gearbox);
   - "elsewhere Ra 1.6" and "Journals ground Ra 0.4" (spindle; a surface finish and a
     grind op, not finishes);
   - "then install PEM hardware" (enclosure; an assembly op).

   Each one is then repeated on every operation ("routing incomplete: finish ... not
   routed", 6 to 10 times per part). Parse the finish into processes, surface-finish
   requirements and operations. Ask once.

Also: on the welded bracket, the weldment notice (30) is (c). The question already
carries it.

Real decisions that read well: workholding on OT-1001 op 30 ("soft jaws or a pin fixture
through the bores assumed; confirm workholding"), gauge R&R ("no gauge meets 10:1 for a
0.02 band; best is CMM at 6.7:1"), and the geometric tolerance to attach to its feature.

Real decisions with poor wording:
- "C015 and C014 measure the same value with different tolerances" (quad) does not say
  which one the print governs.
- "material ... is not in the shop material list" (5 of 8 heroes: A356-T6, 42CrMo4,
  5052-H32, 6063-T5, 316) is right for the demo shop. Say so: "the demo shop list; load
  your own (docs/shop-setup.md)".

## Punch list

Owner areas: tool-plan, tool-ui, drawing, carbon, docs, site.

### Blockers

| # | Area | Where | Finding | Fix |
|---|---|---|---|---|
| P1 | tool-ui | `api/app.py:137-143`, `web/src/api.ts:200-207`, `UploadDialog.tsx` | A user cannot enter print tolerances, datums or notes. Every characteristic starts at the general tolerance and all the accuracy work is invisible (path A vs B above). The form also drops `finish`. | Add a requirements/notes field to `POST /parts` (JSON, or a `.meta.json` upload alongside the STEP) and to the upload form, routed through `part_from_meta`. Add `finish` to the form. |
| P2 | tool-plan | `inspection/plan.py:1753`, `:911-914`; `routing/draft.py:123`; finish parsing | Flag noise: 251 of 350 flags are (c) and 46 are (b) (table above). This is the owner's "a lot of flags". | Raise the five draft-level conditions once per draft. Parse the finish into processes, surface requirements and ops. |
| P3 | tool-ui | `web/src/mock/hero/*`, `web/scripts/hero_mock.py` | The GUI demo data predates the accuracy work (summary.json, 27 Nov: robot 95/95 chars and 11/11 ops flagged). `hero_mock.py` builds `PartInput` without requirements, and its docstring says the drawing stage "is not in this tree yet". | Regenerate through `part_from_meta` after P2, and fix the docstring. |
| P4 | carbon | Carbon, OT-1001 Active make method v2 (created 2026-11-28 07:43 UTC) | Carbon shows the rejected routing: 11 ops with 4 VMC setups plus a 5-axis op (108 min setup). The current draft has 8 ops with 2 mill setups. The approval record reads `approved_by: "testbench/release_hero.py"`, `approved_at: null`. To an ERP admin or a QM this is an unapproved release by a script. The site's Carbon screenshot and `docs/status/carbon_db.json` (11 ops, 95 chars) show the same stale release. | Re-release OT-1001 from a current draft, approved by a named person in the API flow. Refuse a release whose approval has no time. Then retake the screenshot and regenerate `carbon_db.json` (G050). |
| P5 | site | `site/src/content/docs/docs/*.md` (what the site's Docs nav serves) | The site's docs contradict main. **quickstart:** "the compose file and the review UI are still being built"; UI on `:5173` (compose serves the UI and API on `:8000`). **carbon:** "Business plan" (unverified); tells you to set `CARBON_COMPANY_ID`, which nothing reads; "Without a key, the mock backend is used" (false, `CARBON_BACKEND` selects it); "Release batches calls" (unverified); no mapping file, documents, approval record or DB backend. **mcp:** "being built" (it is built and tested) and does not say it needs the API running (`--api-url`). | Generate the site docs from `docs/*.md`, or make each page a short summary that links to the file on main. |

### Major

| # | Area | Where | Finding | Fix |
|---|---|---|---|---|
| P6 | tool-plan | welded bracket draft | Routed as one machined block, 145 x 132 x 82 bar, with 5 mill ops and no cut, fit-up or weld op. It is flagged, so not an escaped error, but the draft is useless to the engineer. | When the weldment question is open, draft cut list, weld and machine-after-weld ops from the bodies, or draft no routing and say so. |
| P7 | tool-plan | spindle shaft draft | The material says "Q&T 28-32 HRC, journals induction hardened 52-56 HRC" and the finish says "Journals ground Ra 0.4". There is no heat-treat op (the shop has `Outside: heat treat`), no grind op, and one lathe op for a 317 mm two-ended shaft. The machinist expects turn, flip, turn; heat treat; grind journals. | Read heat treatment from the material spec and grinding from the surface requirement. Add a second turning setup when both ends have features. |
| P8 | carbon / tool-plan | Carbon `methodOperation`; routing manual ops | Manual ops carry laborTime = machineTime (saw 1.05/1.05, deburr 1.43/1.43, inspection 7.55/7.55). Carbon costs both, so the estimate double-counts these ops. | Set machine time to 0 on manual work centers (deburr, wash, inspection bench, pack), and to cut time only on the saw. |
| P9 | deploy | `docker-compose.yml:9-15` | Compose passes only the `CARBON_*` variables, `MFGR_SHOP_CONFIG` and `MFGR_MAX_UPLOAD_MB`. `MFGR_CARBON_MAPPING`, `MFGR_HISTORY_FILE`, `MFGR_AUTH_*`, `MFGR_INDEPENDENT_APPROVAL` and `MFGR_CARBON_TEST_INSTANCE` never reach the container, so the proxy-auth and ITAR guides do not work with Docker as written. QUICKSTART now says so. | Pass them through, with empty defaults. |
| P10 | site | home and parts title blocks | Text is cut with no ellipsis, and the cut changes a spec: the home OT-1001 FINISH reads "Clear anodize, MIL-A-8625 Type I" but the part is Type II Class 1. The gearbox finish and the titles are cut too. | Wrap or ellipsize. Never cut inside a spec. |
| P11 | site / README | README L8, L28, L29, L35, L118, L119, L124 vs L153, L154, L155, L159, L160 (site branch) | Stale or unbacked claims (round-3 notes below). The demo page says "the web build failed in this run". | Fix each line, or drop the claim until it is backed. Rebuild the demo. |
| P12 | drawing | sheet confidence reasons | "matches no dimension on the drawing; shown as a note" on pattern pitches, gusset sizes and pocket floors (robot, heatsink, enclosure, welded). Characteristics are still not 1:1 with balloons (G007). | Dimension pattern pitch and first-of-field on the view. Balloon gusset and pocket sizes. |
| P13 | docs | public repo | Internal host, user path, key file and network URLs in docs and scripts. **Fixed in e82257a:** scripts read `OT_TEST_HOST`/`OT_TEST_USER`/`OT_TEST_KEY`/`OT_TEST_WSL_DISTRO` (`scripts/testhost.sh`) and stop when one is unset; docs say "the test machine" / `<test-host>`. Verified on the test machine (`jtest.sh` 6 passed, `jssh.sh` ok). | Rewriting history is the owner's call. The old values remain in earlier commits. |

### Minor

| # | Area | Where | Finding | Fix |
|---|---|---|---|---|
| P14 | naming | `mcp/server.py:239` ("mfg-release MCP server"), image `mfg-release:local`, site "package will be renamed" | Three names for one product. | Pick OpenTraveler (or keep `mfgr` as the package) and say it once. |
| P15 | site | parts title block | Flatness renders as "0 +0.05/-0". | Render it as an FCF ("flatness 0.05"). |
| P16 | carbon | test instance | Leftover work centers "Test VMC", "Test Saw", "Test Deburr", "Test Inspect", "Test Anodize (outside)" next to the shop's own. `overheadRate` is 0 on every work center, though the shop data has a plant overhead rate. | Clean the test rows out of the showcase company (or use a separate company for tests). Map overhead or document why it is 0. |
| P17 | carbon | OT-1001 item files | Only the STEP is attached. There is no drawing PDF or DXF, and no stock line (AL6061-T6 not mapped). Both are flagged in `customFields.mfgr.flags`, but an admin opening the item sees a bare method. | Map the showcase material. Attach the drawing once it passes, or note that it is withheld until it passes. |
| P18 | tool-plan | quad motor mount | "C015 and C014 measure the same value with different tolerances" does not say which governs. | Name the print value and the duplicate. Drop the duplicate. |

### Fixed by the panel this round (docs only)

- **9488e67:**
  - QUICKSTART: the missing env vars (mapping, history, geometry limits) with defaults; the compose passthrough caveat; a note that the upload takes no print tolerances and the form has no finish field; `<your ...>` in place of carbon.example.com/crbn_xxx.
  - TESTBENCH: the 200-part figures marked withdrawn; the claim that `testbench.json` is committed removed; the timing note fixed.
  - shop-setup: the G010 "known gap" text replaced (it is done).
  - calibration-from-review and revision-eco: the G020/G018 rows marked closed.
- **e82257a:** P13 (scripts and docs).

### README and site notes (site agent)

Line numbers are on the site branch README.
- **L8:** the badge reads `docs/status/testbench.json`, which was removed (G049).
- **L28:** "2 lines left flagged" is stale. The table above has 30 to 71 per hero.
- **L29:** "651 faces, 293 features": regenerate from the current geometry run.
- **L35:** "times still being calibrated" is fair, but say what calibrates them (your history file).
- **L118:** the reason text differs from the code ("default general tolerance; engineer must confirm").
- **L119:** "wider than the shop allows" is false. The interval limit is a constant in code, not a shop setting.
- **L124 vs L153:** results are both "published" and "withdrawn".
- **L154:** weldments "Planned" is stale (the fail-safe and gussets are merged).
- **L155:** "Learning from reviewer edits: Planned" is partly built (`MFGR_HISTORY_EDITS=1`).
- **L159, L160:** as in P5.
- **Site footer and changelog:** "rev C, preview only, not published". Keep it until launch.

## G001-G050 status (against a16fcec)

| Gap | Round 2 | Now | Evidence |
|---|---|---|---|
| G001 | pending | **partly** | With the print (path B), print tolerances reach the plan: OT-1001 has 4 critical characteristics, C017 PCD is from the print, and bores carry H7. Through the upload (path A) nothing reaches it (P1). |
| G002 | partly | partly | No sheet published on the site (0 of 8). Checker round 11 failed every sheet. |
| G003 | pending | **partly** | Turned parts and parts with print DRFs get frames. OT-1001 still shows "print gives no datum reference frame" on 5 lines and an assumed edge datum on the pocket profiles. |
| G004 | pending | **closed in drafting, open in Carbon** | OT-1001 drafts 2 mill setups (op 1 vise, op 2 flip in soft jaws), but Carbon still holds the 4 + 5-axis routing (P4). The welded bracket's 5 setups come from P6. |
| G005 | closed | closed | |
| G006 | closed | closed | |
| G007 | pending | **partly** | OT-1001: 31 characteristics (95 in round 1). The drawing still says "matches no dimension" for pocket floors and pattern pitches (P12). |
| G008 | partly | partly | Plus P9: the compose file drops the auth variables. |
| G009 | open | open | |
| G010 | pending | **closed** | `routing/shop.py: wc_data` reads `WorkCenter.physics`, over the demo data for the id, over the demo data for the kind. Doc updated. |
| G011-G015 | closed | closed | |
| G016 | partly | closed (DB and HTTP, G045) | The showcase item has no stock line because the material is not mapped (P17). |
| G017 | closed | closed | |
| G018 | partly | **partly** | The record is written and read back, but the showcase record has no time and names a script (P4). |
| G019, G020 | closed | closed | |
| G021, G022 | open | open | "AQL 1.0 is a placeholder" still drafted. |
| G023, G024 | closed | closed | |
| G025-G029 | open | open | G026: OT-1001 op 30 now names its workholding, a start. |
| G030 | partly pending | **partly** | The weldment fail-safe holds: the welded bracket raises the multi-body question and nothing is marked ready. The routing is still one block (P6). There is no flat pattern. |
| G031 | partly | partly | |
| G032, G033 | closed | closed | |
| G034 | open | open | There are no export buttons in the UI. |
| G035 | open | open | |
| G036 | partly | **closed** | Approver-owns sentence in the dialog and QUICKSTART (df8b442). |
| G037 | closed | closed | |
| G038-G044 | as round 2 | unchanged | |
| G045 | open | **closed** | HTTP backend parity merged (09719fb). |
| G046 | open | **closed** | The service-role key is refused unless the instance is a test instance (4d4d138). |
| G047 | open | **closed** | `MFGR_INDEPENDENT_APPROVAL=1` merged. |
| G048 | open | **closed** | Exports audited, with printed-by/at and a superseded watermark (da2b883). |
| G049 | open | open | The badge and site still point at the removed `testbench.json`. |
| G050 | open | **open, confirmed** | Carbon's Active OT-1001 method is the rejected 11-op routing (P4). |

New gaps from this round (G051 to G060): P1 is G051, P2 G052, P3 G053, P4 (approval
record by a script) G054, P5 G055, P6 G056, P7 G057, P8 G058, P9 G059 and P10 G060.
P13 is closed.
