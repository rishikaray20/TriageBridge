"""Reference-based comparison families, formed per model."""

from __future__ import annotations

import pytest

from tests.fakes_evaluation import record
from triagebench.domain.errors import ConfigurationError
from triagebench.evaluation.comparisons import reference_comparisons
from triagebench.evaluation.paired import PairingMode

pytestmark = pytest.mark.unit

RECORDS = [
    record("a1", escalate=True, config="es-s", label="es", model="small"),
    record("a1", escalate=False, config="re-s", label="react", model="small"),
    record("a1", escalate=False, config="co-s", label="cove", model="small"),
    record("a1", escalate=True, config="es-l", label="es", model="large"),
    record("a1", escalate=True, config="re-l", label="react", model="large"),
    record("a1", escalate=True, config="all", label="escalate_all", model="none"),
]


def test_reference_vs_every_other_label_per_model() -> None:
    requests = reference_comparisons(RECORDS, "es")
    pairs = [(r.config_a, r.config_b) for r in requests]
    assert pairs == [("es-l", "re-l"), ("es-s", "co-s"), ("es-s", "re-s")]
    assert all(r.family == "confirmatory" for r in requests)
    assert all(r.mode is PairingMode.FALSE_DISMISSAL for r in requests)


def test_restrict_to_named_labels_and_set_family_and_mode() -> None:
    requests = reference_comparisons(
        RECORDS, "es", others=["react"], family="dev", mode=PairingMode.CORRECTNESS
    )
    assert [(r.config_a, r.config_b) for r in requests] == [("es-l", "re-l"), ("es-s", "re-s")]
    assert {(r.family, r.mode) for r in requests} == {("dev", PairingMode.CORRECTNESS)}


def test_unknown_reference_is_rejected() -> None:
    with pytest.raises(ConfigurationError, match="missing"):
        reference_comparisons(RECORDS, "missing")
