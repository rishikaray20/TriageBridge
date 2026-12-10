# 0027. Read-only results dashboard

Date: 2026-12-10. Status: accepted (final build, Step 8).

## Context

Reviewers and analysts should be able to browse results (configurations, trade-offs,
ablations and single alert investigations) without a Python setup, the 80 GB datasets,
OpenSearch or a local model. The system is decision support: the dashboard must never
close or change anything.

## Decision

- **Data.** `tb report build` also writes `results/<id>/report/dashboard.json`
  (`evaluation/reporting/dashboard.py`): the report tables, the figure list and, per
  alert, every configuration's decision, outcome against the label (TP/FN/FP/TN, as in the
  false-dismissal file) and ledger steps (text cut to 400 characters). Ledgers are read
  through a reader confined to `data/runs` (ADR 0025).
- **API** (`interfaces/api/`, FastAPI): GET only, over those files, never over labels,
  ledgers or stores. Pydantic response models validate the files and define the OpenAPI
  document; the web types are generated from it (openapi-typescript), so a server change
  that breaks the client fails `tsc`. Security: 127.0.0.1 only (`tb dashboard serve`;
  `--container` listens inside a container whose port is published on 127.0.0.1), Host
  allowlist against DNS rebinding, CORS only for the Vite dev server, CSP without
  third-party origins, `nosniff`, `DENY` framing, no Swagger UI (it loads a CDN), no
  `server` header, path parameters validated and looked up, never joined into paths.
- **Web app** (`web/`): Vite, React 19, TypeScript strict, MUI 9, TanStack Query, React
  Router. Pages: Overview, Compare (summary and comparison tables, trade-off and model
  figures), Alert investigation (missed-attack filter, decision cards with ledger steps,
  analyst override demo kept in `localStorage`), Ablations (forest plot, latency). Text is
  rendered as React children; ESLint bans `dangerouslySetInnerHTML` and enforces nesting
  depth <= 3 and complexity <= 10.
- **Demo.** `docker compose --profile demo up` builds the web app and serves it with the
  API over the committed `results/` at http://127.0.0.1:8000: read-only root file system,
  all capabilities dropped, `no-new-privileges`, uid 1000, 512 MB memory limit, images
  pinned by digest. OpenSearch moved into the `lab` and `dashboards` profiles so the demo
  starts alone; `docker compose up -d opensearch` and `tb lab up` still start it.
- **Tests.** Python: `tests/unit/interfaces/test_dashboard_api.py` (routes, 404/422,
  traversal, headers, host and CORS, read-only). Web: Vitest + Testing Library (coverage
  >= 80 %), one Playwright smoke test against the built app and the committed results.

## Consequences

- Figures are the report PNGs, not interactive charts; the same numbers are in the tables
  next to them. Interactive charts can later draw the chart data (`domain/chart.py`).
- The override never reaches a server; a real deployment would need authentication and an
  audit trail first.
