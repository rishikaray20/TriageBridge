# Dependencies and tool versions

Checked 2026-12-02 on PyPI and the GitHub releases API; exact versions are pinned in
`uv.lock`.

## Runtime

| Package | Locked | Used for |
|---|---|---|
| httpx | 0.29.0 | dataset downloads (streaming, `Range` resume); `MockTransport` in tests |
| opensearch-py | 3.2.0 | SIEM store client |
| pydantic | 2.14.4 | validation of config files at the edges |
| pydantic-settings | 2.16.3 | settings from YAML + `TB_*` environment (`YamlConfigSettingsSource`) |
| PyYAML | 6.0.4 | config and `servers.yaml` |
| structlog | 26.1.0 | JSON logs with `run_id` and `component` |
| typer | 0.29.3 | CLI |

## Development

| Package | Locked |
|---|---|
| ruff | 0.17.6 |
| mypy | 2.4.1 |
| import-linter | 2.17 |
| pytest | 9.2.0 |
| pytest-cov | 7.1.0 |
| pre-commit | 4.7.0 |
| types-PyYAML | 6.0.12.20261122 |

## Containers and CI

| Item | Version | Source |
|---|---|---|
| opensearchproject/opensearch | 3.10.0 | Docker Hub tags API |
| opensearchproject/opensearch-dashboards | 3.10.0 | Docker Hub tags API |
| astral/uv (dev container) | 0.13.8-python3.12-trixie-slim | Docker Hub tags API |
| actions/checkout | v7.0.1 (node24) | GitHub releases API, `action.yml` |
| astral-sh/setup-uv | v10.4.1 (inputs `version`, `python-version`, `enable-cache`, `cache-dependency-glob`) | GitHub releases API, `action.yml` |

CI pins uv 0.13.8 to match the dev container.

## Phase 3 additions (verified 2026-12-05)

Resolved by `uv add` from PyPI and import-tested natively on this Windows machine (Smart App
Control on) in a throwaway venv before adding them to the project.

| Package | Version | Native import | Use |
|---|---|---|---|
| duckdb | 2.0.1 | ok (`select 42`) | results store (one row per decision) |
| matplotlib | 3.11.2 (+ contourpy 1.4.0, kiwisolver 1.5.1, pillow 13.0.0, fonttools 4.69.1) | ok (`Agg`, PDF and PNG saved) | report figures |
| numpy | 2.5.5 (already a lightgbm dependency; now declared) | ok | bootstrap resampling |
| hypothesis (dev) | **pinned 6.155.7** | ok | property-based tests |
| fastapi / uvicorn | 0.165.1 / 0.55.0 | ok | dashboard API (added with the API package) |

Hypothesis: from 6.156.1 (2026-07-03) PyPI ships only platform wheels with a compiled
`hypothesis/_native` module; on this machine importing 6.170.28 fails with "DLL load failed
while importing _native: An Application Control policy has blocked this file". 6.155.7
(2026-06-21) is the last release whose only wheel is `py3-none-any`, checked with the PyPI
JSON API (`https://pypi.org/pypi/hypothesis/json`, file names per release). Revisit the pin
when Smart App Control is no longer a constraint.

scipy remains unusable natively (ADR 0016), so the exact McNemar test uses the binomial
distribution computed with `math.comb`, and the bootstrap uses numpy only.
