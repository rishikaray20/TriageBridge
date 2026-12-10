"""Reference-based comparison families, formed per model."""

from __future__ import annotations

import pytest

from tests.fakes_evaluation import record
from triagebench.domain.errors import ConfigurationError
from triagebench.evaluation.comparisons import labelled_comparisons, reference_comparisons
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


def test_labelled_pairs_keep_their_order_and_families() -> None:
    records = [
        record("a1", escalate=True, config="es", label="es", model="small"),
        record("a1", escalate=False, config="re", label="react", model="small"),
        record("a1", escalate=True, config="esq", label="es-q", model="large"),
        record("a1", escalate=True, config="req", label="react-q", model="large"),
        record("a1", escalate=True, config="ch", label="challenger", model="small"),
    ]
    pairs = [("es", "react", "confirmatory"), ("es-q", "react-q", "confirmatory")]
    pairs.append(("challenger", "es", "h3"))
    requests = labelled_comparisons(records, pairs)
    assert [(r.config_a, r.config_b, r.family) for r in requests] == [
        ("es", "re", "confirmatory"),
        ("esq", "req", "confirmatory"),
        ("ch", "es", "h3"),
    ]


def test_labelled_pairs_without_records_are_refused() -> None:
    with pytest.raises(ConfigurationError, match="without records"):
        labelled_comparisons(RECORDS, [("es", "self_refine", "confirmatory")])
