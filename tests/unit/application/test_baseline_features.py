from __future__ import annotations

import math
from array import array
from dataclasses import replace
from datetime import timedelta

import pytest

from tests.builders import DB, T0, WEB, alert
from tests.fakes_baselines import InMemoryAlertSearch
from triagebench.application.baselines.features import (
    BASE_FEATURES,
    OTHER_CODE,
    AlertTable,
    FeatureSchema,
    count_related,
    group_feature_name,
    related_window,
)
from triagebench.domain.alert import Alert
from triagebench.domain.errors import InvariantViolationError

pytestmark = pytest.mark.unit

HOUR = timedelta(hours=1)


def _schema(**overrides: object) -> FeatureSchema:
    values: dict[str, object] = {
        "rule_ids": ("31101", "9701"),
        "hosts": ("db-1", "web-1"),
        "groups": ("attack", "web"),
        "related_window": HOUR,
    }
    values.update(overrides)
    return FeatureSchema(**values)  # type: ignore[arg-type]


def _leveled(item: Alert, level: int | None) -> Alert:
    return replace(item, severity_level=level)


def test_feature_names_and_categoricals() -> None:
    schema = _schema()
    assert schema.feature_names == (*BASE_FEATURES, "group_attack", "group_web")
    assert schema.categorical_features == ("rule_id", "host")


def test_encode_is_deterministic_and_codes_follow_sorted_vocabulary() -> None:
    schema = _schema()
    item = alert(rule_id="9701", groups=("web", "attack"), at=T0 + timedelta(hours=13))
    row = schema.encode(item, 7)
    assert row == schema.encode(item, 7)
    assert row == (2.0, 2.0, 5.0, 13.0, 7.0, 1.0, 1.0)


def test_unseen_categories_go_to_other_and_unseen_groups_are_ignored() -> None:
    schema = _schema()
    item = _leveled(alert(rule_id="99999", groups=("brand-new",), host=WEB), None)
    row = schema.encode(replace(item, host=replace(WEB, name="new-host")), 0)
    assert row[0] == OTHER_CODE
    assert row[1] == OTHER_CODE
    assert math.isnan(row[2])
    assert row[5:] == (0.0, 0.0)


def test_group_feature_names_are_sanitised() -> None:
    assert group_feature_name("web:scan[1]") == "group_web_scan_1_"


@pytest.mark.parametrize(
    "overrides",
    [
        {"rule_ids": ("b", "a")},
        {"hosts": ("x", "x")},
        {"groups": ("a-b", "a_b")},
        {"related_window": timedelta(0)},
        {"related_window": -HOUR},
        {"version": "alert-features-v0"},
    ],
)
def test_schema_rejects_invalid_values(overrides: dict[str, object]) -> None:
    with pytest.raises(InvariantViolationError):
        _schema(**overrides)


def test_schema_round_trips_through_its_dict() -> None:
    schema = _schema()
    data = schema.to_dict()
    assert data["related_window_seconds"] == 3600
    assert FeatureSchema.from_dict(data) == schema


@pytest.mark.parametrize(
    "change",
    [
        {"rule_ids": None},
        {"hosts": "web-1"},
        {"related_window_seconds": True},
        {"related_window_seconds": 1.5},
        {"feature_names": ["rule_id"]},
    ],
)
def test_schema_from_dict_rejects_malformed_forms(change: dict[str, object]) -> None:
    data = _schema().to_dict()
    data.update(change)
    with pytest.raises(InvariantViolationError):
        FeatureSchema.from_dict(data)


def test_schema_from_dict_reports_missing_keys() -> None:
    data = _schema().to_dict()
    del data["groups"]
    with pytest.raises(InvariantViolationError, match="groups"):
        FeatureSchema.from_dict(data)


def test_related_window_is_half_open_before_the_alert() -> None:
    window = related_window(T0, HOUR)
    assert window.start == T0 - HOUR
    assert window.end == T0


def _edge_alerts() -> list[Alert]:
    t = T0 + timedelta(hours=5)
    return [
        alert("target", at=t),
        alert("same-time", at=t),
        alert("at-start", at=t - HOUR),
        alert("just-before-start", at=t - HOUR - timedelta(microseconds=1)),
        alert("just-before-t", at=t - timedelta(microseconds=1)),
        alert("after", at=t + timedelta(seconds=1)),
        alert("other-host", at=t - timedelta(minutes=5), host=DB),
        alert("other-scenario", at=t - timedelta(minutes=5), scenario_id="lab2"),
    ]


def test_related_count_window_edges_in_both_paths() -> None:
    alerts = _edge_alerts()
    table = AlertTable()
    for item in alerts:
        table.add(item)
    counts = table.related_counts(HOUR)
    assert counts[0] == 2  # at-start and just-before-t
    search = InMemoryAlertSearch(alerts)
    assert count_related(search, alerts[0], HOUR) == 2
    assert search.calls[-1][2] == "web-1"
    assert search.calls[-1][3] == 1


def _mixed_alerts() -> list[Alert]:
    items: list[Alert] = []
    for index in range(40):
        rule, groups = ("31101", ("web", "attack")) if index % 3 else ("9701", ("dovecot",))
        item = alert(
            f"a-{index:03d}",
            at=T0 + timedelta(minutes=7 * index + (index % 5)),
            rule_id=rule,
            groups=groups,
            host=WEB if index % 4 else DB,
            scenario_id="lab" if index < 30 else "lab2",
        )
        items.append(_leveled(item, None if index % 11 == 0 else index % 16))
    return items


def test_training_path_matches_inference_path() -> None:
    alerts = _mixed_alerts()
    table = AlertTable()
    for item in alerts:
        table.add(item)
    schema = table.schema(HOUR, min_count=1)
    values = table.matrix(schema, table.related_counts(HOUR))
    width = len(schema.feature_names)
    search = InMemoryAlertSearch(alerts)
    for index, item in enumerate(alerts):
        expected = array("f", schema.encode(item, count_related(search, item, HOUR)))
        got = values[index * width : (index + 1) * width]
        assert [x if not math.isnan(x) else "nan" for x in got] == [
            x if not math.isnan(x) else "nan" for x in expected
        ]


def test_schema_vocabulary_respects_min_count() -> None:
    alerts = _mixed_alerts()
    table = AlertTable()
    for item in alerts:
        table.add(item)
    assert table.schema(HOUR, min_count=1).rule_ids == ("31101", "9701")
    rare = table.schema(HOUR, min_count=20)
    assert rare.rule_ids == ("31101",)
    assert rare.groups == ("attack", "web")
    with pytest.raises(InvariantViolationError):
        table.schema(HOUR, min_count=0)


def test_scenario_ranges_and_matrix_length_check() -> None:
    alerts = _mixed_alerts()
    table = AlertTable()
    for item in alerts:
        table.add(item)
    assert len(table) == 40
    assert [(r.scenario, r.start, r.end) for r in table.scenario_ranges()] == [
        ("lab", 0, 30),
        ("lab2", 30, 40),
    ]
    with pytest.raises(InvariantViolationError):
        table.matrix(table.schema(), [0])


def test_empty_table_has_no_ranges() -> None:
    assert AlertTable().scenario_ranges() == ()
