# Architecture

TriageBench-Local is a hexagonal (ports and adapters) Python package (ADR 0001). The domain
and use cases know nothing about OpenSearch, files, HTTP or SQLite; adapters implement ports;
one composition root wires everything; the CLI only talks to use cases.

## Layers

```mermaid
flowchart TB
    cli["interfaces/cli<br/>Typer commands"]
    boot["bootstrap<br/>settings, logging, Container"]
    app["application<br/>use cases"]
    ports["ports<br/>Protocols"]
    domain["domain<br/>entities, value objects, invariants"]
    adapters["adapters<br/>opensearch, datasets, parsers, storage, system, ground_truth"]
    eval["evaluation<br/>(Phase 3)"]

    cli --> boot
    cli --> app
    boot --> adapters
    boot --> app
    app --> ports
    app --> domain
    ports --> domain
    adapters --> ports
    adapters --> domain
    eval -.-> adapters
```

Import rules are enforced by import-linter (`pyproject.toml`, 7 contracts):

1. Layers point inwards: interfaces > bootstrap > adapters and evaluation > application >
   ports > domain.
2. `domain` imports none of pydantic, pydantic-settings, structlog, PyYAML, opensearch-py,
   httpx or Typer (standard library only in practice).
3. `application` and `ports` import none of opensearch-py, httpx, Typer, PyYAML or
   pydantic-settings.
4. `interfaces` never imports adapters directly; only `bootstrap` creates concrete classes.
5. The OpenSearch, dataset, ground-truth and system adapter packages are independent of each
   other.
6. Ground truth (`adapters.ground_truth`) is unreachable, even indirectly, from domain, ports,
   application, and the OpenSearch, dataset, storage and system adapters.
7. `interfaces` does not import the ground-truth adapters directly; `bootstrap` wires them
   into the data-building use cases only.

## Data flow (Phase 1)

```mermaid
flowchart LR
    zenodo[("Zenodo / GitHub<br/>pinned, MD5-verified")] -->|tb data download| raw[("data/raw")]
    raw -->|LogFileSource + ParserRegistry| ingest[TelemetryIngestionService]
    ingest -->|TelemetryWriter| tel[("OpenSearch<br/>telemetry-&lt;scenario&gt;")]
    raw -->|AlertSource| load[AlertLoadingService]
    load -->|AlertWriter| al[("OpenSearch<br/>alerts-&lt;scenario&gt;")]
    raw -->|LabelProvider| gt[GroundTruthBuildService]
    gt -->|GroundTruthRepository| sqlite[("SQLite<br/>data/ground_truth")]
    al --> report[DataReportService]
    sqlite --> report
    report --> md["docs/data_report.md"]
    al --> freeze[SplitFreezeService]
    sqlite --> freeze
    freeze --> manifest["config/splits.manifest.json<br/>+ splits.lock"]
```

Labels flow only into SQLite, the data report and the split freeze. Nothing writes labels to
OpenSearch, and the strict index mappings would reject them (ADR 0009).

## The negative-evidence rule in the domain

A query result is one of `HIT`, `EMPTY_WITH_COVERAGE`, `EMPTY_NO_COVERAGE`, `UNSUPPORTED` or
`ERROR` (`domain/query.py`). An empty result cannot be constructed without a
`CoverageReport`, and its status is derived from the report: it is `EMPTY_WITH_COVERAGE` only
if every requested source has data for the host and window and no gap of the configured
bucket size (`coverage.bucket_minutes`, default 60). Phase 2's evidence-sufficiency check can
therefore treat an empty search as negative evidence only when coverage was verified.

```mermaid
flowchart LR
    q[TelemetryQuerySpec] --> s{fields allowed?}
    s -- no --> U[UNSUPPORTED]
    s -- yes --> e{index exists / no error?}
    e -- no --> E[ERROR]
    e -- yes --> h{hits > 0?}
    h -- yes --> H[HIT]
    h -- no --> c[CoverageInspector]
    c --> k{all sources complete?}
    k -- yes --> EW[EMPTY_WITH_COVERAGE]
    k -- no --> EN[EMPTY_NO_COVERAGE]
```

## Extension points

- New log format: write a `LogParser`, register it in the parser table. No other class
  changes (`application/parsing.py`).
- New alert source or dataset: implement `AlertSource` / `LogFileSource` /
  `ScenarioCatalog` / `DatasetProvider`, wire it in `bootstrap/container.py`.
- New labelling method: implement `LabelProvider` with a new method version; old labels stay.
- Contract tests in `tests/contracts` check that fakes and adapters of the same port behave
  alike.

## Package map

| Package | Contents |
|---|---|
| `domain` | `Alert`, `TelemetryEvent` (field allowlist), `TimeWindow`, `Scenario`, `Host`, `QueryResult`, `CoverageReport`, `GroundTruthLabel`, `SplitManifest`, report types, errors |
| `ports` | Protocols: alerts, telemetry (sources, parsers, writers, query, coverage), ground truth, datasets, reporting, system |
| `application` | ingestion, alert loading, labels build, data report, split freeze and guard, downloads, environment, lab |
| `adapters.parsers` | syslog (+ auth, dnsmasq, dovecot extractors), Apache, auditd, Suricata EVE, OpenVPN, Exim |
| `adapters.datasets.ait` | config, layout, provider (download, verify, unpack), catalogue, log files, alert readers, parser table |
| `adapters.opensearch` | mappings, documents, gateway, telemetry writer/query, coverage inspector, alert store |
| `adapters.ground_truth` | SQLite repository, AIT label providers |
| `adapters.storage` | JSON checkpoints, split files, Markdown report |
| `adapters.system` | tool probes, Docker Compose lab controller |
| `bootstrap` | settings (YAML + env), structlog setup, `Container` |
| `interfaces.cli` | `tb` commands |
| `evaluation` | placeholder for Phase 3 |
