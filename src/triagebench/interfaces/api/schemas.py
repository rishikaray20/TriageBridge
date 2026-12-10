"""Response models of the dashboard API; they validate `dashboard.json` and define OpenAPI.

pydantic belongs at the edges (CLAUDE.md); this is one. The web client's types are
generated from the OpenAPI document these models produce (openapi-typescript).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")


class Table(_Model):
    """A report table (cells are plain text)."""

    name: str
    caption: str
    columns: list[str]
    rows: list[list[str]]
    numeric: list[bool]


class Figure(_Model):
    """A figure drawn by `tb report build`; the PNG is under `/figures/{name}.png`."""

    name: str
    kind: str
    title: str
    note: str


class Step(_Model):
    """One ledger entry of a decision."""

    step: int
    kind: str
    tool: str
    status: str
    summary: str
    decision: str


class Decision(_Model):
    """One configuration's decision on an alert, with its outcome against the label."""

    config_id: str
    config: str
    model: str
    decision: str
    forced: bool
    forced_cause: str | None
    seconds: float
    tool_calls: int
    outcome: str
    steps: list[Step]


class Alert(_Model):
    """An alert with every configuration's decision."""

    alert_id: str
    scenario: str
    attack: bool
    decisions: list[Decision]


class AlertSummary(_Model):
    """An alert in the list: outcomes per configuration label, no steps."""

    alert_id: str
    scenario: str
    attack: bool
    outcomes: dict[str, str]


class Experiment(_Model):
    """Experiment metadata."""

    id: str
    name: str
    decisions: int
    label_method: str
    resamples: int
    seed: int
    reference: str | None


class Tables(_Model):
    """The report tables; absent ones are null."""

    summary: Table | None = None
    comparisons: Table | None = None
    latency: Table | None = None


class ExperimentDetail(_Model):
    """Experiment metadata, tables and figures."""

    experiment: Experiment
    tables: Tables
    figures: list[Figure]


class Document(ExperimentDetail):
    """The whole `dashboard.json` (internal; alerts are served separately)."""

    schema_version: int
    alerts: list[Alert]


class Health(_Model):
    """Liveness and how many experiments are available."""

    status: str
    experiments: int
