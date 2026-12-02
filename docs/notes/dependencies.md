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
