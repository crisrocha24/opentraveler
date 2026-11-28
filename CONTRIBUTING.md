# Contributing

Thanks for looking. The project is early, so open an issue before starting a
large change.

## Ground rules

- Modules exchange only the types in `src/mfgr/model.py`. Read `docs/CONTRACTS.md`
  first. Model changes add optional fields only.
- Numbers (times, dimensions, tolerances) come from code, never from a language model.
- A line may be marked `ready=True` only if it is provably right. Anything uncertain
  is flagged with a reason a person can act on.
- Dependencies must be permissive (MIT, BSD, Apache-2.0, ISC, MPL-2.0). No GPL, AGPL,
  non-commercial or unlicensed code. Do not copy code from Carbon (AGPL); interface
  facts such as table, column and route names are fine.
- No customer names or customer data, including in test fixtures and screenshots.

## Development

```sh
uv sync --python 3.12
uv run pytest
```

New features need tests. A routing, inspection or drawing change should add or
update a testbench case with a known answer.

## Pull requests

- Keep each PR to one change and explain why it is needed.
- CI must pass.
- By contributing you agree your contribution is licensed under Apache-2.0.
