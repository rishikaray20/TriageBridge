"""Comparison families built from configuration labels (ADR 0020).

The pre-registered family compares one reference configuration (our method) with every
other configuration on the same model. Labels repeat across models, so pairs are formed
per model from the decision records.
"""

from __future__ import annotations

from collections.abc import Iterable

from triagebench.domain.errors import ConfigurationError
from triagebench.domain.experiment import DecisionRecord
from triagebench.evaluation.paired import PairingMode
from triagebench.evaluation.service import ComparisonRequest


def reference_comparisons(
    records: Iterable[DecisionRecord],
    reference: str,
    others: Iterable[str] = (),
    family: str = "confirmatory",
    mode: PairingMode = PairingMode.FALSE_DISMISSAL,
) -> tuple[ComparisonRequest, ...]:
    """Reference label vs each other label (or only `others`), per model, as config ids.

    Raises:
        ConfigurationError: If the reference label has no records.
    """
    by_model: dict[str, dict[str, str]] = {}
    for record in records:
        by_model.setdefault(record.model, {})[record.config_label] = record.config_id
    wanted = set(others)
    requests: list[ComparisonRequest] = []
    for model in sorted(by_model):
        configs = by_model[model]
        if reference not in configs:
            continue
        for label in sorted(configs):
            if label == reference or (wanted and label not in wanted):
                continue
            requests.append(ComparisonRequest(configs[reference], configs[label], mode, family))
    if not any(reference in configs for configs in by_model.values()):
        msg = f"no records for reference configuration {reference!r}"
        raise ConfigurationError(msg)
    return tuple(requests)
