# Expert panel review, round 1

- **Scope.** Everything as it stands on origin/main at 03b1c85:
  - docs (README, CONTRACTS, QUICKSTART, TESTBENCH, carbon-test-instance, drawing-checklist, reviews/round-2);
  - code in `src/mfgr/*`;
  - the eight hero parts (`examples/hero/*.meta.json` and renders);
  - the Carbon release evidence (`docs/status/carbon_db.json`, OT-1001: 11 ops, 95 characteristics);
  - the review UI (`web/` and the shots4 screenshot set);
  - the round-2 drawing samples;
  - the site branch (`site/readme-pages` README and site/).
- **Panel.** Nine practitioners, each with 15+ years in their seat, and each has watched at least one "AI manufacturing" tool get bought, piloted and quietly dropped. They wrote in their own voice. Every finding below was checked against the code or a screenshot. Where a number is quoted, it is from the artifact named.
- **Severity.** Four levels:
  - **blocker**: a real shop cannot use it for production work;
  - **major**: a shop could pilot it, but would not keep it;
  - **minor**: an annoyance a shop would tolerate;
  - **nice-to-have**: something a shop would pay more for.

## Verdict in one paragraph

The skeleton is right, and better than most commercial attempts:
- geometry, then rules, then physics times, then confidence and reasons, then a named approval, then a release that reads back;
- an append-only audit table;
- a Draft-first make method in Carbon;
- no LLM writing numbers;
- the "flag it and say why" stance.

Not one panelist would put a OT-1001-style output on their floor today:
- The drawing and the inspection plan disagree on the part's two critical bores. The drawing says H7; the plan and Carbon say ±0.15 and "0 critical".
- The routing plans four VMC setups and a 5-axis setup for one bracket (496 min of setup for 25 pieces).
- Any typed name can approve.
- The ERP admin found that a release rewrites Carbon work-center rates.
- There is no inch mode.

None of this is a dead end. Each item has a concrete fix, listed in the gap list at the end. Twelve gaps in areas no other agent owns were filled in this round (marked **filled**).

---

## 1. Manufacturing engineer (40-person CNC job shop, 20 years)

| # | Day one | Why it blocks real use | Sev | Fix |
|---|---|---|---|---|
| ME-1 | "Four VMC setups at 73 to 91 minutes each, *then* a 5-axis op at 108 minutes, on one 218 mm bracket. That's 8.3 hours of setup for 25 parts. I'd run it as two ops on the trunnion, or op1/op2 in a vise with a fixture plate for the pockets." (shots4/04: ops 20-60, footer "Setup 496.3 min") | The setup plan drives the quote, the schedule and the floor. A plan that double-books setups is wrong by 3-4x on the dominant cost of a short lot, and no engineer will edit five operations into two on every part. | blocker | Add setup consolidation to routing: search the machine set for the fewest clampings that reach every access direction (3+2 on the 5-axis covers several faces), with a workholding model (vise, soft jaws, fixture plate, op1/op2 flip), and choose by total lot cost. Show the runner-up plan beside the chosen one. |
| ME-2 | "Where do I put *my* machines? `WORK_CENTER_DATA` is keyed by your demo ids. My `VF2` gets a zero-kW spindle, default fixture time, default prove-out." (`routing/shop.py: wc_data`) | The times are not the shop's. A shop with its own work centers gets the generic defaults silently, and roughing is not power-limited at all (`spindle_kw <= 0 -> inf`). | blocker | Routing reads `WorkCenter.physics` (an optional model field, added this round, filled from the shop CSV), and flags any cutting work center that has no spindle power. The CSV import is **filled** (`mfgr.shopio`, docs/shop-setup.md). |
| ME-3 | "Op 20 says 'Mill setup 1: features from +Z, 34 features'. My operator needs: vise or plate, jaw type, where zero is, which program, which tools." | The routing is not an instruction. A planner retypes every op. | major | Op instructions: workholding, the datum/zero (from the datum reference frame), the tool list derived from features, and an NC program number field the programmer fills. Carry them to the Carbon op description or work instructions. |
| ME-4 | "The meta says stock is plate 190 x 80 x 30. The draft says bar rect 224 x 75 x 30. Which one did purchasing buy?" (robot_elbow_bracket.meta.json against shots4/04) | Stock sizing feeds the saw, the cut list, material cost and the purchase order. Two answers means neither is trusted. | major | Add a shop stock catalog (CSV of standard sizes the shop buys, inch and metric), with facing and saw-kerf allowances. A stock size given on the part overrides inference, with a flag if it does not contain the part. |
| ME-5 | "When I fix a time, does it learn?" | The edits are kept (`Draft.edits`), but nothing fed them back, and nothing ingested job actuals. | major | **filled.** `rows_from_actuals` joins ERP actuals to drafts. `rows_from_edits` turns review edits into opt-in rows (`source=engineer_edit`). `MFGR_HISTORY_FILE` feeds the pipeline. See docs/calibration-from-review.md. |
| ME-6 | "Answering 'lot size' after I edited ops throws my edits away." (QUICKSTART, review rules) | Engineers answer the lot-size question last. Losing work trains them to stop using the tool. | major | On redraft, re-apply each edit whose op (same work center and features) or characteristic (same id and feature) still exists. Report the ones that no longer apply. |
| ME-7 | "Op 60 is tagged 'Setup 3 · +Y', the same label as op 40." (shots4/04) | Confusing setup identity on the timeline and in the table. | minor | Number setups per routing (S1..Sn), unique across machines. |

## 2. CNC programmer / lead machinist

| # | Day one | Why it blocks real use | Sev | Fix |
|---|---|---|---|---|
| CNC-1 | "34 features in one +Z setup with 1.6 min run per part across 4 VMC setups, but 11.5 min machine on op 20. Fine. But show me the tool list: a 10 mm end mill for R6 corners, a 3.3 drill, an M4 tap, a 5.5 drill and a 9.5 c-bore. That's 6-8 tools, and tool loads are half my setup." | Without a tool list, the setup estimate can't be checked and the tool crib can't kit the job. | major | Emit the tool list per op from features (drill/tap/c-bore/end mill by corner radius), with tool count driving the tool-load element already in the physics. Export it on the traveler. |
| CNC-2 | "Compound-angle holes go to a 5-axis op, but nothing says whether it's 3+2 or simultaneous, and the fixture for a trunnion is different from a vise." | 3+2 is a different setup and cycle model from simultaneous 5-axis; quoting both the same is wrong. | major | Classify 5-axis ops as 3+2 (indexed) or simultaneous (surface normal varies along the toolpath). Time indexed moves explicitly. |
| CNC-3 | "Saw 1.3 min per part on 75 x 30 aluminum bar. OK. Deburr 1.8 min on a bracket with 15 fillets and 6 pockets. Light." | Small ops add up on short lots. They are exactly where the shop's own history should win quickly. | minor | History calibration (now possible) fixes this per shop. Show "calibrated on N rows" on each op. |
| CNC-4 | "No feeds and speeds visible. I don't need yours, but I need to see the assumed Vc/fz so I can tell why your run time is off." | Opaque physics can't be argued with, so it gets ignored. | minor | The breakdown dict already exists. Show the assumed cutting data and the MRR per op in the expand row. |

## 3. Quality manager (AS9100D / ISO 9001)

| # | Day one | Why it blocks real use | Sev | Fix |
|---|---|---|---|---|
| QM-1 | "The print calls the 47 and 30 bores H7 and the 150 centre distance ±0.02, all critical. Your plan says C004 'hole dia 30.00 ±0.15, caliper', and the footer says **0 critical**. And you released that into Carbon: 95 characteristics, 0 critical." (shots4/07; shots4/23; meta tolerances; drawing_hero_robot_elbow_bracket.png) | The drawing and the inspection plan are two documents that disagree on key characteristics. An auditor writes that up as a major nonconformance (AS9100 8.5.1, 8.6). An inspector checking a ±0.021 bore with calipers passes scrap. | blocker | One requirement source: part requirements (PMI, or the engineer's print tolerances as CSV/JSON) drive the plan. The drawing renders from the plan's limits. Add a cross-check test that every limit on the drawing equals its plan characteristic, and fail the draft if not. |
| QM-2 | "Positions are 'from datum' where the datum is the bounding-box corner. There is no datum reference frame anywhere." (plan.py `_positions`, drawing has no datum symbols) | A position measured from an arbitrary corner is not a requirement anyone can verify, repeat or defend. A CMM program can't be written against it. | blocker | Datum selection (primary mounting face, secondary/tertiary bores or edges) shared by the drawing and the plan. Hole patterns become true position to the DRF with one characteristic per pattern requirement (n instances), not X and Y per hole from a corner. |
| QM-3 | "95 characteristics for this bracket, and the drawing has about 36 balloons." | FAI must account for every *drawing* characteristic one to one (AS9102 Form 3). A plan that doesn't match the balloons is two plans. | blocker | The plan is derived from the drawing's callouts (or the drawing from the plan), with a 1:1 balloon map and range balloons for multi-characteristic callouts. Overall bounding-box sizes are characteristics only when the drawing dimensions them. |
| QM-4 | "Where's my AS9102? Form 1, Form 2, Form 3." | No FAI package means the tool doesn't touch what my inspectors spend their week on. | blocker | **filled.** `mfgr.exports.as9102`: Forms 1-3 in xlsx (openpyxl, MIT) and csv. It includes balloon reference locations, a Key designator, requirements in mm or inch with inward-rounded limits, Form 2 material and special-process specs parsed from the material/finish text, results judged against limits when supplied, and a NOT APPROVED stamp on unapproved drafts. API: `GET /drafts/{id}/exports/fai`. |
| QM-5 | "Confirm a line with an empty PATCH and it goes green as 'engineer confirmed'. 'Accept flagged and approve' clears every flag with one checkbox." (QUICKSTART step 4; shots4/19) | Approval without evidence. Every default tolerance can be rubber-stamped in one click, and the record says "accepted as drafted" with no reason. | blocker | A confirm with no value change needs a reason. Accept-flagged needs a reason per line, and is refused for critical characteristics and for default tolerances on features that have a print requirement. Optionally, quality signs the plan and the ME signs the routing (two-person rule). |
| QM-6 | "Sampling is 'first + last' for 25 pieces, and 'AQL 1.0 placeholder' at 500+. My quality manual says c=0 by lot size, and some customers flow down 100% on key characteristics." | Sampling is a quality-system decision, not a default. | major | Configurable sampling tables (c=0 by lot range, Z1.4 level), per shop and per customer, with keys always at 100%. |
| QM-7 | "Gauge picks ignore what's in my crib and whether it's in calibration. No MSA flag on a 10:1 miss beyond the text." | A plan that names a gauge we don't own, or one overdue for calibration, is a finding. | major | A gauges CSV (type, range, resolution, asset number, calibration due date). Selection only from it; flag GR&R-needed characteristics. |
| QM-8 | "CMM: I need something my CMM software can read." | Re-keying 95 characteristics into the CMM is the work the tool should save. | major | **partly filled.** `mfgr.exports.qif`: a QIF 3 characteristics document (definitions, nominals, items, KC designators). Remaining: datum frame and feature nominals (needs QM-2), XSD validation in CI, and QIF Results import back into Form 3. |
| QM-9 | "Who signed what is in a SQLite file on the app box. Carbon shows a service user." | The ERP record has no traceable approval. | major | Write the approver, time and content hash into the Carbon records (customFields or notes), and attach the approved drawing PDF to the item. |

## 4. Mechanical design / drafting checker (ASME Y14.5-2018, Y14.100)

| # | Day one | Why it blocks real use | Sev | Fix |
|---|---|---|---|---|
| DC-1 | "Your own round 2 says it: 0 of 11 sheets pass. GD&T as notes with a ±0 suffix, datums defined in notes, 'Ø6.8 THRU (TAP DRILL FOR M8)', 82.564 and 144.436 ordinates off the bounding box." (round-2.md S1-S15) | The drawing is a contract document, and these are reject-on-sight defects. | blocker | Close round-2 S1-S15 in the generator, then re-review. |
| DC-2 | "The title block says ASME Y14.5, but the general tolerance block is a home-made metric table. US customers expect a decimal-place block (.X / .XX / .XXX); metric customers expect ISO 2768-m/f by name." | A tolerance scheme the customer doesn't recognise gets queried on every PO. | major | A shop-configurable general-tolerance scheme: inch decimal-place block, ISO 2768 class or the shop's own. The inspection defaults (`inspection/tolerances.py`) must use the same scheme. |
| DC-3 | "DRAWN / CHECKED / APPROVED stay blank after approval. No distribution or export-control marking field." | Unsigned title block; no place for an ITAR/EAR or CUI marking that defense customers require. | major | Fill the title block from the approval record at release, and add configurable marking fields (distribution statement, export control, CUI banner). |
| DC-4 | "Weldment drawn as one solid with 'WIDE STEP' callouts. Sheet metal part without a flat pattern." (round-2 S7) | Weldments need item balloons, a parts list and weld symbols; sheet metal needs a flat pattern with bend lines for the laser. | major | Recognise multi-body STEP as an assembly or weldment (BOM plus weld symbols). Unfold sheet metal into a flat DXF with bend table. |

## 5. Operations / production manager

| # | Day one | Why it blocks real use | Sev | Fix |
|---|---|---|---|---|
| OPS-1 | "The lot timeline is nice. But 8.3 h of setup on a 25-piece job means my schedule is fiction until an engineer redoes it." | See ME-1. Capacity planning in Carbon inherits it. | blocker | ME-1. |
| OPS-2 | "There's no traveler. My floor runs on paper." | Without a traveler, a released job isn't runnable. | blocker | **filled.** `mfgr.exports.traveler`: a landscape PDF (reportlab) with a Code 128 barcode, lot hours, sign-off columns, checks per op by balloon number, inch or mm, and a red NOT APPROVED watermark on unapproved drafts. API: `GET /drafts/{id}/exports/traveler`. |
| OPS-3 | "How do I try this without my engineers losing a week?" | Adoption dies in the first week if the pilot has no shape. | major | **filled.** docs/pilot-playbook.md: 5 of your own parts, a scoring sheet, and a go/no-go rule set before you start. |
| OPS-4 | "No queue, move or wait times, and no outside-processing lead time on the ops." | Carbon's schedule and promise dates need them. | minor | Per-work-center queue/move defaults in the shop CSV, and supplier lead time on outside ops (see ERP-3). |

## 6. ERP administrator (runs Carbon)

| # | Day one | Why it blocks real use | Sev | Fix |
|---|---|---|---|---|
| ERP-1 | "Your release *updates my work centers*: name, labor rate, machine rate, if they differ from your JSON." (`carbon/db_backend.py _ensure_work_center`, the UPDATE on a mismatch) | The ERP owns master data. A drafting tool that silently rewrites costing rates corrupts every open job's cost roll-up. This alone gets the integration switched off. | blocker | Map our work-center and process ids to existing Carbon records (a mapping table, set once by the admin). Never update rates; report differences. Create records only with an explicit opt-in. |
| ERP-2 | "No bill of material line. The make method has no stock item, so MRP never buys the bar and the job costs no material." (db_backend docstring: methodMaterial not written) | A job with no material is not a job. | major | Write the stock as a `methodMaterial` line: a stock item by material and size, quantity per part including kerf and facing. Link it to the saw op. |
| ERP-3 | "Anodize goes in as an op with 0 minutes and no supplier." (shots4/04 op 90) | Purchasing has nothing to PO and no lead time; the schedule ignores a 5-10 day trip. | major | Release outside ops as Carbon outside operations with a supplier process, lead time and cost placeholder. The flag stays until purchasing fills them. |
| ERP-4 | "Multi-site: you pick the first location by name and create work centers there." (`_location`) | Wrong site for any multi-plant company. | major | Configure the location per shop config, one shop config per site. |
| ERP-5 | "Re-release of a changed draft makes a new Draft method version and archives the Active one. Good. What about rev B while rev A has open jobs? Who approved the change, and why?" | No ECO record, effectivity or reason. | major | **doc filled** (docs/revision-eco.md describes the flow as built and the gaps). Code: an ECO reason field required on a new revision, a diff endpoint between revisions, and a partial-FAI trigger list. |
| ERP-6 | "The drawing and STEP never reach Carbon." | The floor and quality look in the ERP, not in your app. | major | Upload the approved PDF/DXF/STEP as item documents at release, and include them in the read-back check. |
| ERP-7 | "Item created as 'Part', 'Make', unit EA. Fine for defaults. Item posting group, tracking type, default location?" | Admins need to set defaults their way. | minor | Item defaults configurable per shop config. |

## 7. Shop owner / GM

| # | Day one | Why it blocks real use | Sev | Fix |
|---|---|---|---|---|
| GM-1 | "If your time is 30% low and I quote off it, who eats it? 'Provably right' on the README makes my lawyer nervous." | Liability framing decides whether a GM lets it near a quote. | major | Say plainly that `ready` means every check passed, and that the approving engineer owns the content. Show the calibration evidence (MAPE per work center on the shop's own history) before anyone quotes from it. |
| GM-2 | "What does it save me? Show me minutes per part number, on my parts, against my planner." | No ROI evidence on real parts yet; every number is on demo parts. | major | The pilot playbook's scoring sheet records planner minutes with and without the tool, the edit rate per line, and the time error against actuals. |
| GM-3 | "Open source and free is great. Who do I call when it breaks during a customer audit?" | Support model. | nice-to-have | A support statement and a release cadence; out of scope for code. |

## 8. IT / security lead (defense supplier, CUI/ITAR, NIST 800-171, CMMC L2)

| # | Day one | Why it blocks real use | Sev | Fix |
|---|---|---|---|---|
| SEC-1 | "Compose publishes port 8000 on all interfaces with no auth and no TLS. Anyone on the shop LAN can approve and release." (docker-compose.yml; api/auth.py demo) | 800-171 3.1.1/3.1.2 (access control), 3.5.x (identification and authentication), 3.13.8 (crypto in transit). It fails on day one. | blocker | Compose binds 127.0.0.1 by default (**filled**). Ship a reverse-proxy recipe with TLS and OIDC/LDAP forward-auth that sets the authenticated user (**doc filled**, docs/on-prem-itar.md). In code, ship a header-trust authenticator that only works behind the proxy, plus role checks (see QM-5). |
| SEC-2 | "Air-gapped: your Dockerfile pulls node, npm, PyPI and ghcr at build time." | It can't be built inside an enclave. | blocker | **doc filled.** An offline bundle procedure: build outside, `docker save`, transfer, `docker load`, verify the hash. Code: publish signed images and an SBOM per release. |
| SEC-3 | "Does anything leave the building? Any model calls, telemetry, fonts, CDN?" | CUI cannot transit to a vendor. | major (verified OK) | Verified: no LLM, telemetry or CDN calls in `src/` or `web/src`. The only outbound path is the configured Carbon backend, which must be self-hosted Carbon inside the boundary for CUI. Documented in on-prem-itar.md with a check (run with no default route). Add a CI test that greps for outbound hosts. |
| SEC-4 | "The MCP approve tool takes an engineer's name as a string." | With demo auth, an assistant can approve in anyone's name. | major | MCP approve requires an authenticated session (or is removed); the API already lets an authenticated name win. |
| SEC-5 | "CARBON_API_KEY sits in env and compose files." | Secrets in env leak into `docker inspect` and support bundles. | minor | Support `*_FILE` variables (Docker secrets). Scope the Carbon key to the needed modules. **doc filled.** |
| SEC-6 | "Audit is append-only in SQLite. Good. Where does it go for retention, and who can read it?" | 3.3.x (audit and accountability) needs central collection and protection. | minor | Export the audit trail as JSONL/syslog. Document backup and retention (**doc filled**). |

## 9. Estimator / quoting lead

| # | Day one | Why it blocks real use | Sev | Fix |
|---|---|---|---|---|
| EST-1 | "Give me cost per part at 1, 5, 25, 100. Setup amortisation is the whole game on prototypes." | Times alone don't make a quote. | major | **filled.** `mfgr.exports.quote`: per-op setup cost, run cost and per-part cost at quantity breaks, from the shop's own rates. Unconfirmed times are marked; outside processing is left for the supplier price. API: `GET /drafts/{id}/exports/quote`. |
| EST-2 | "No material cost, no stock size I can buy, no outside-processing price or lead time." | A quote without material and OSP is half a quote. | major | Add material price per kg (or per stock size) to the shop config, and a stock catalog (ME-4). Add OSP supplier price lists (lot charge + per part + lead days). The quote sheet says "material not priced" until then. |
| EST-3 | "Prototype teams send 30 parts in a zip. One at a time won't do." | Quoting throughput. | major | Batch upload (zip/folder), with a summary of the batch: cost at quantity breaks and flags per part. |
| EST-4 | "Imperial: my customers send inch STEP and inch prints." | See G009. | blocker | Units mode (plan filled: docs/units-imperial.md). |

---

## Gap list (prioritised)

Owner areas: geometry, routing, inspection, drawing, carbon, web, api, docs, deployment, exports.

**filled** means it was done in this round, on this branch; **route** means it goes to the owning agent through main.

| Gap | Area | Severity | Gap | Fix | Status |
|---|---|---|---|---|---|
| G001 | inspection + drawing | blocker | Print/engineer tolerances don't reach the plan. On OT-1001 the H7 bores and ±0.02 centre distance are ±0.15 defaults and "0 critical" in the plan and in Carbon, while the drawing shows H7. | One requirement source drives plan → drawing. Add a drawing-limits == plan-limits cross-check, and fail the draft if they differ. | route |
| G002 | drawing | blocker | 0/11 sheets pass (round-2 S1-S15). | Fix the generator per round-2. | route |
| G003 | inspection + drawing | blocker | No datum reference frame. Positions are from the bounding-box corner. | Datum selection shared by the drawing and the plan; patterns become true position to the DRF. | route |
| G004 | routing | blocker | Setup plan over-counts clampings: 4 VMC setups plus a 5-axis op, 496 min of setup on OT-1001. | Setup consolidation across machines, a workholding model, choice by lot cost, and the runner-up shown. | route |
| G005 | carbon | blocker | Release rewrites Carbon work-center name and rates when they differ. | Admin-owned id mapping. Never update rates, report differences, create only on opt-in. | route |
| G006 | api + web | blocker | Approval integrity: free-text identity, an empty PATCH counts as a confirm, accept-all with one checkbox, no roles. | An auth adapter (header-trust behind the proxy) and roles. A reason is required for confirm-unchanged and per accepted line. Critical and print-required lines cannot be accepted as drafted. | route |
| G007 | inspection + drawing | blocker | The plan (95 characteristics) doesn't map 1:1 to the drawing balloons (about 36). | Derive one from the other with range balloons and a pattern count. | route |
| G008 | deployment | blocker | No auth/TLS, LAN-exposed port, and the build needs internet. | Compose binds localhost (**filled**). Proxy + TLS + forward-auth recipe and offline bundle (**doc filled**). Signed images + SBOM (route). | partly filled |
| G009 | drawing, inspection, web, exports | blocker | mm only; US shops work in inches. | Units mode per the plan. Exports do inch now. | exports **filled**, plan **filled** (docs/units-imperial.md), rest route |
| G010 | routing | blocker | The shop's own work centers get default time-model data (spindle 0 kW means no power limit). | Read `WorkCenter.physics` (new optional field); flag a cutting WC without spindle_kw. | model + CSV **filled**, routing read route |
| G011 | exports | blocker | No AS9102 FAI forms. | Forms 1-3 xlsx/csv. | **filled** |
| G012 | exports | blocker | No shop-floor traveler. | Traveler PDF. | **filled** |
| G013 | routing (calibration input) | blocker | No way to ingest job history. Calibration needs feature vectors the shop can't produce. | Actuals CSV joined to stored drafts by part/rev/op seq, refused on a work-center mismatch; `MFGR_HISTORY_FILE`. | **filled** (`mfgr.shopio`) |
| G014 | docs | major | No pilot path for a skeptical shop. | Pilot playbook. | **filled** |
| G015 | docs | major | No shop-setup guide (work centers, rates, materials, history CSV). | Shop-setup guide. | **filled** |
| G016 | carbon | major | No BOM/stock line in the make method. | `methodMaterial` stock line with quantity per part. | route |
| G017 | carbon | major | Outside processing released with 0 time and no supplier or lead time. | Carbon outside operation with supplier, lead days and cost; flag until filled. | route |
| G018 | carbon | major | Drawing/STEP not attached in Carbon; approver and hash not recorded in Carbon. | Item documents and approval fields at release; part of the read-back. | route |
| G019 | carbon | major | Multi-site: first location by name. | Configurable location per shop config. | route |
| G020 | api | major | Answering a question discards line edits. | Re-apply edits that still match after the redraft; report the rest. | route |
| G021 | inspection | major | Sampling: first+last and an AQL placeholder. | Configurable c=0 / Z1.4 tables per shop and customer; keys at 100%. | route |
| G022 | inspection | major | Gauge choice ignores the shop's gauge list and calibration status. | Gauges CSV; MSA flag. | route |
| G023 | exports | major | No CMM-readable export. | QIF 3 characteristics. | **filled** (partial: no DRF or feature nominals, no XSD in CI) |
| G024 | exports | major | No quote numbers (quantity breaks). | Quote sheet from shop rates. | **filled** (material/OSP price route to G025) |
| G025 | routing + model | major | No material prices, stock catalog or OSP price lists; stock inference disagrees with the part requirement (OT-1001). | Stock catalog CSV, price per kg / per size, supplier lists; a part stock override. | route |
| G026 | routing | major | Ops aren't instructions: no workholding, zero, tool list or NC program number. | Op instruction fields plus a tool list from features. | route |
| G027 | routing | major | 5-axis not classified as 3+2 or simultaneous. | Classify and time it. | route |
| G028 | drawing + inspection | major | General tolerance scheme is home-made metric under an ASME note. | Configurable scheme: inch decimal block / ISO 2768 / shop; shared with `inspection/tolerances.py`. | route |
| G029 | drawing | major | Title block not signed from the approval; no export-control/CUI marking. | Fill from the approval record; marking fields. | route |
| G030 | geometry + drawing | major | No assemblies/weldments (multi-body), no sheet-metal flat pattern. | Multi-body → BOM/weld symbols; unfold to flat DXF. | route |
| G031 | docs + api | major | No revision/ECO flow: reason, effectivity, diff, partial FAI. | Flow doc (**filled**). Code: ECO reason, revision diff endpoint, partial-FAI list. | doc **filled**, code route |
| G032 | docs | major | How review edits feed calibration was undocumented (and they didn't). | Doc plus opt-in edit rows. | **filled** |
| G033 | mcp | major | The MCP approve tool takes a name string. | Require an authenticated session or remove approve from MCP. | route |
| G034 | web | major | No UI for exports, shop CSV upload, history import, calibration status or revision diff. | Pages/buttons on the new endpoints. | route |
| G035 | web + api | major | No batch upload. | Zip/folder upload with a batch summary. | route |
| G036 | docs (README) | major | "Provably right" framing; no responsibility statement. | Reword: ready = all checks passed; the approver owns the content. | route (README owned elsewhere) |
| G037 | deployment | major | ITAR/air-gap and 800-171 mapping undocumented. | On-prem/ITAR notes. | **filled** |
| G038 | api | minor | Secrets only via env. | `*_FILE` support. | route |
| G039 | api | minor | Audit trail stays in SQLite. | JSONL/syslog export; retention doc. | doc **filled**, code route |
| G040 | carbon | minor | No queue/move/wait or OSP lead times on ops. | Shop CSV defaults → Carbon op fields. | route |
| G041 | web | minor | Setup labels repeat across machines (op 60 "Setup 3"). | Unique S1..Sn. | route |
| G042 | routing | minor | Assumed cutting data hidden from the reviewer. | Show Vc/fz/MRR in the op expand row. | route |
| G043 | exports | minor | QIF output not validated against the official XSD. | Validate in CI where the schema is available. | open (mine) |
| G044 | carbon | minor | Item defaults (tracking, posting group, location) are fixed. | Per-shop item defaults. | route |

## Filled this round (this branch)

| What | Where | Tests |
|---|---|---|
| AS9102 Forms 1-3, xlsx + csv; results judged; NOT APPROVED stamp; inch mode | `src/mfgr/exports/as9102.py` | `tests/test_exports.py` |
| Traveler PDF: barcode, lot hours, sign-off, checks by op, watermark | `src/mfgr/exports/traveler.py` | same |
| QIF 3 characteristics | `src/mfgr/exports/qif.py` | same |
| Quote sheet at quantity breaks | `src/mfgr/exports/quote.py` | same |
| Inch display with inward-rounded limits; a closed zone is an error | `src/mfgr/exports/units.py` | same |
| `GET /drafts/{id}/exports/{fai,traveler,qif,quote}?units=mm\|in` | `src/mfgr/api/app.py` | covered by module tests; API test route |
| Shop CSV → ShopConfig (inch envelopes, per-machine physics, all problems at once) | `src/mfgr/shopio/shop_csv.py` | `tests/test_shopio.py` |
| Actuals CSV → calibration rows; edits as opt-in rows; `MFGR_HISTORY_FILE` | `src/mfgr/shopio/history_csv.py`, `src/mfgr/pipeline.py` | same |
| Optional `WorkCenter.physics` | `src/mfgr/model.py` | same |
| Compose binds 127.0.0.1 | `docker-compose.yml` | - |
| Guides | `docs/pilot-playbook.md`, `docs/shop-setup.md`, `docs/on-prem-itar.md`, `docs/calibration-from-review.md`, `docs/revision-eco.md`, `docs/units-imperial.md`, `docs/exports.md` | - |
