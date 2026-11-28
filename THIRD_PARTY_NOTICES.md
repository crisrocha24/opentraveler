# Third-party notices

OpenTraveler is Apache-2.0. It uses the packages below, unmodified, as installed
dependencies. Versions are the minimums in `pyproject.toml`; check each package's
own license file for the exact terms of the version you install.

## Python runtime dependencies

| Package | License | Notes |
|---|---|---|
| pydantic | MIT | |
| build123d | Apache-2.0 | CAD kernel API |
| cadquery-ocp (OCP) | Apache-2.0 (bindings) | pulled in by build123d; wraps OCCT |
| Open CASCADE Technology (OCCT) | LGPL-2.1 with Open CASCADE exception | shipped inside the OCP wheel, loaded dynamically, not modified |
| ezdxf | MIT | DXF output |
| numpy | BSD-3-Clause | |
| scikit-learn | BSD-3-Clause | |
| mapie | BSD-3-Clause | conformal prediction intervals |
| fastapi | MIT | |
| uvicorn | BSD-3-Clause | |
| httpx | BSD-3-Clause | |
| python-multipart | Apache-2.0 | |
| pg8000 | BSD-3-Clause | PostgreSQL driver for the Carbon database backend |
| reportlab | BSD-3-Clause | PDF output |
| mcp | MIT | Model Context Protocol server |

## Development dependencies

| Package | License |
|---|---|
| pytest | MIT |
| pytest-timeout | MIT |

## Site (`site/`)

| Package | License |
|---|---|
| Astro | MIT |
| Starlight (@astrojs/starlight) | MIT |
| IBM Plex Sans / Plex Mono (via @fontsource) | SIL Open Font License 1.1 |
| three.js | MIT |

## LGPL components

OCCT is the only LGPL component. It ships inside the OCP wheel that users install
from PyPI; OpenTraveler imports it and does not copy, modify or statically link its
code. You can replace it with a compatible build of your own.
