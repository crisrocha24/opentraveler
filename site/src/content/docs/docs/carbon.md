---
title: Carbon setup
description: Connect OpenTraveler to Carbon ERP.
---

OpenTraveler works with [Carbon ERP](https://carbon.ms). It is not affiliated with Carbon Manufacturing Systems.

## Requirements

- A Carbon company on the **Business plan**, which includes API access.
- An API key with permission to create items, make methods, operations and inspection plans.

## Configuration

Set the key in the environment of the API process:

```sh
export CARBON_API_KEY=...        # never commit this
export CARBON_COMPANY_ID=...
```

Without a key, the mock backend is used. The tests and the demo always use the mock.

## What Release writes

1. The item (part number, revision, description).
2. A make method with one operation per routing line, on the mapped work centers and processes.
3. An inspection plan with one characteristic per inspection line.
4. A read-back of everything written. Any difference from the approved draft fails the release and is listed in `ReleaseResult.readback_diff`.

## Rate limits

Carbon applies API rate limits. Release batches calls where the API allows it, retries throttled calls with backoff and reports the number of calls in `ReleaseResult.calls`.

## Licensing note

Carbon is AGPL. OpenTraveler contains no Carbon code; it only uses the public interface (table, column and route names).
