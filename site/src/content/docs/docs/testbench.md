---
title: Testbench
description: How OpenTraveler is tested end to end and how results are published.
---

The testbench runs parts with known answers through the whole pipeline: geometry, routing, inspection plan, drawing, release to a mock Carbon and read-back.

## What is measured

| Measure | Meaning |
|---|---|
| Released | Parts whose release completed with an empty read-back diff |
| Escaped errors | Lines marked `ready` whose value differs from the known answer. The target is zero. |
| First-pass yield | Parts whose every line was `ready` and correct, with no reviewer edit |
| Flag rate | Lines flagged for review. Lower is better only while escaped errors stay at zero. |

## Running

Tests and the testbench run on a build server, not on a laptop:

```sh
scripts/jtest.sh <run-name>
```

## Publishing

After a run, `scripts/publish_results.sh` copies the results gallery into `site/public/results/` and commits it to the `pages-results` branch. The site shows results only while `docs/status/testbench.json` exists on main; without it, the results page, the landing page and the README badge read "rerun in progress". The site build writes the badge file (`status/testbench.json`) from that status file.

Results are published by a script that a maintainer runs. The project does not use self-hosted GitHub Actions runners: on a public repository, pull requests from forks could run code on them.
