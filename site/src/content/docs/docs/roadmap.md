---
title: Roadmap
description: What is planned after v0.1.
---

What works today is listed under Status in the [README](https://github.com/jeranaias/opentraveler#status). This page lists planned work only.

## Next: drawings inside Onshape

Status: planned, after v0.1.

- OpenTraveler plans the drawing as it does today (views, dimensions, tolerances, datums, GD&T, notes), then builds it as a native Onshape Drawing from the shop's own drawing template.
- Views: base, projected, section, detail, isometric.
- Associative dimensions tied to model edges, with every tolerance type: limits, basic, deviation, fits.
- Datum symbols and targets, feature control frames, surface finish, hole callouts, centerlines and centermarks, notes, BOM and revision tables.
- Title block filled from part properties.
- Every placed item is checked against the plan, nothing is left dangling, and a PDF is exported.
- The engineer reviews it against the company drafting standard, adds what the API cannot place (hole tables) and releases in Onshape as usual.

It uses Onshape's public REST API. No Onshape code is used.

## Also planned

- An Onshape connection card in Settings, next to Carbon.
- User and role management beyond the approver list (single sign-on groups mapped to who may approve and release).

- Full inch mode in drafts, the review UI and drawings (exports already display inches): [docs/units-imperial.md](https://github.com/jeranaias/opentraveler/blob/main/docs/units-imperial.md).
- A live HTTP release run against Carbon, once an instance with the API_KEYS entitlement is available ([Carbon setup](/opentraveler/docs/carbon/)).
- The testbench rerun after the accuracy fixes, published on the [results page](/opentraveler/results/).
