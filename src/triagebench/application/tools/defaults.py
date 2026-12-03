"""The default tool set, built from the four ports the tools may use."""

from __future__ import annotations

from triagebench.application.tools.alerts import RelatedAlertsTool
from triagebench.application.tools.coverage import CheckCoverageTool
from triagebench.application.tools.enrich import EnrichEntityTool
from triagebench.application.tools.search import CountEventsTool, SearchEventsTool
from triagebench.application.tools.timelines import (
    EntityTimelineTool,
    LogonTimelineTool,
    ProcessTreeTool,
)
from triagebench.ports.alerts import AlertSearch
from triagebench.ports.telemetry import CoverageInspector, TelemetryQuery
from triagebench.ports.tools import AssetDirectory, InvestigationTool

TOOL_NAMES = (
    "search_events",
    "count_events",
    "entity_timeline",
    "logon_timeline",
    "process_tree",
    "related_alerts",
    "check_coverage",
    "enrich_entity",
)


def default_tools(
    telemetry: TelemetryQuery,
    coverage: CoverageInspector,
    alerts: AlertSearch,
    assets: AssetDirectory,
    max_rows: int,
    max_chars: int,
) -> list[InvestigationTool]:
    """All investigation tools, in the order offered to models.

    Args:
        telemetry: Coverage-aware telemetry search.
        coverage: Per-source coverage of a host and window.
        alerts: Search over the SIEM's alert index.
        assets: Offline asset documentation.
        max_rows: Row cap per result (`investigation.max_rows`).
        max_chars: Text budget per result (`investigation.max_result_chars`).
    """
    return [
        SearchEventsTool(telemetry, coverage, max_rows, max_chars),
        CountEventsTool(telemetry, coverage, max_rows, max_chars),
        EntityTimelineTool(telemetry, coverage, max_rows, max_chars),
        LogonTimelineTool(telemetry, coverage, max_rows, max_chars),
        ProcessTreeTool(max_chars),
        RelatedAlertsTool(alerts, max_rows, max_chars),
        CheckCoverageTool(coverage, max_chars),
        EnrichEntityTool(assets, max_chars),
    ]
