"""Build-time rules for the E3 ablation settings (docs/notes/ablations.md).

- A gate requirement must be satisfiable with the configured tools; otherwise every
  dismissal would be blocked trivially (e.g. `coverage_verified` without `check_coverage`).
- The coverage-blind view hides the empty-status distinction from the model, so the gate
  must not enforce the requirements whose feedback explains it (`coverage_verified`,
  `empty_results_covered`): the negative-evidence rule is switched off in both places.
- The coverage-blind view uses its own system prompt (no explanation of coverage statuses).
"""

from __future__ import annotations

from collections.abc import Iterable

from triagebench.application.strategies.base import REACT_SYSTEM
from triagebench.application.strategies.checklist import Checklist
from triagebench.application.strategies.gate import COVERAGE_TOOL
from triagebench.application.strategies.views import StatusView
from triagebench.domain.errors import ConfigurationError
from triagebench.domain.triage import GateRequirement

COVERAGE_BLIND_SYSTEM = "react/system_coverage_blind"
NEGATIVE_EVIDENCE_RULE = frozenset(
    {GateRequirement.COVERAGE_VERIFIED, GateRequirement.EMPTY_RESULTS_COVERED}
)
"""The gate requirements that implement the negative-evidence rule."""


def system_template(status_view: StatusView, default: str) -> str:
    """The system prompt for `status_view`: the coverage-blind variant replaces react's."""
    if status_view is StatusView.COVERAGE_BLIND and default == REACT_SYSTEM:
        return COVERAGE_BLIND_SYSTEM
    return default


def missing_tools(
    enforced: Iterable[GateRequirement], tools: Iterable[str], checklist: Checklist
) -> dict[GateRequirement, list[str]]:
    """For each enforced requirement that the tools cannot meet, the tools it lacks."""
    available = set(tools)
    needs: dict[GateRequirement, list[str]] = {}
    for requirement in enforced:
        if requirement is GateRequirement.COVERAGE_VERIFIED and COVERAGE_TOOL not in available:
            needs[requirement] = [COVERAGE_TOOL]
        elif requirement is GateRequirement.POSITIVE_BENIGN_EVIDENCE and not (
            checklist.positive_evidence_tools & available
        ):
            needs[requirement] = [f"one of {sorted(checklist.positive_evidence_tools)}"]
        elif requirement is GateRequirement.CHECKLIST_SATISFIED:
            lacking = sorted(_checklist_tools(checklist) - available)
            if lacking:
                needs[requirement] = lacking
    return needs


def check_gate_feasible(
    name: str, enforced: Iterable[GateRequirement], tools: Iterable[str], checklist: Checklist
) -> None:
    """Refuse a gate requirement the configured tools cannot meet.

    Raises:
        ConfigurationError: If an enforced requirement needs a tool that is not configured.
    """
    needs = missing_tools(enforced, tools, checklist)
    if needs:
        detail = "; ".join(f"{req} needs {', '.join(tools_)}" for req, tools_ in needs.items())
        msg = (
            f"strategy {name!r}: gate requirements cannot be met with the configured tools "
            f"({detail}); drop them from `gate_requirements` or add the tools"
        )
        raise ConfigurationError(msg)


def view_conflicts(
    status_view: StatusView, enforced: Iterable[GateRequirement]
) -> list[GateRequirement]:
    """Enforced requirements whose gate feedback would explain what the view hides."""
    if status_view is not StatusView.COVERAGE_BLIND:
        return []
    return [r for r in GateRequirement if r in set(enforced) and r in NEGATIVE_EVIDENCE_RULE]


def _checklist_tools(checklist: Checklist) -> set[str]:
    return {check.tool for group in checklist.groups.values() for check in group.checks}
