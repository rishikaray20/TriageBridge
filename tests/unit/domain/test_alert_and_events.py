from __future__ import annotations

import dataclasses
import re
from datetime import datetime

import pytest

from tests.builders import DB, WEB, alert, event, scenario
from triagebench.domain.alert import Alert
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.frozen import freeze, thaw
from triagebench.domain.ids import aminer_alert_id, telemetry_event_id
from triagebench.domain.provenance import Provenance
from triagebench.domain.scenario import Scenario
from triagebench.domain.telemetry import ECS_FIELDS, TelemetryEvent

pytestmark = pytest.mark.unit

LABEL_LIKE = re.compile(r"label|attack|malicious|ground_truth|truth|is_attack|phase|verdict", re.I)


class TestAlert:
    def test_has_no_label_like_fields(self) -> None:
        names = [f.name for f in dataclasses.fields(Alert)]
        assert not [name for name in names if LABEL_LIKE.search(name)]

    def test_raw_payload_is_deeply_frozen(self) -> None:
        built = alert()
        with pytest.raises(TypeError):
            built.raw["rule"] = {}  # type: ignore[index]
        groups = built.raw["rule"]["groups"]  # type: ignore[index]
        assert groups == ("sshd", "authentication_failed")

    def test_equality_ignores_raw(self) -> None:
        assert alert() == dataclasses.replace(alert(), raw={"other": 1})

    def test_without_raw_keeps_normalised_fields(self) -> None:
        light = alert().without_raw()
        assert light == alert()
        assert light.raw == {}
        assert light.host == alert().host

    @pytest.mark.parametrize(
        ("change", "message"),
        [
            ({"id": " "}, "id"),
            ({"rule_id": ""}, "rule_id"),
            ({"rule_description": ""}, "rule_description"),
            ({"severity_level": 16}, "severity_level"),
            ({"scenario_id": "Bad Name"}, "scenario"),
            ({"timestamp": datetime(2030, 1, 1)}, "timezone"),  # noqa: DTZ001
        ],
    )
    def test_invariants(self, change: dict[str, object], message: str) -> None:
        with pytest.raises(InvariantViolationError, match=message):
            dataclasses.replace(alert(), **change)  # type: ignore[arg-type]


class TestTelemetryEvent:
    def test_rejects_fields_outside_ecs_allowlist(self) -> None:
        with pytest.raises(InvariantViolationError, match="allowlist"):
            event(fields={"labels.attack": "yes"})

    def test_allowlist_has_no_label_like_names(self) -> None:
        assert not [name for name in ECS_FIELDS if LABEL_LIKE.search(name)]

    def test_fields_are_read_only(self) -> None:
        built = event()
        with pytest.raises(TypeError):
            built.fields["user.name"] = "x"  # type: ignore[index]

    def test_requires_event_id(self) -> None:
        with pytest.raises(InvariantViolationError):
            dataclasses.replace(event(), event_id="")

    def test_is_a_value_object(self) -> None:
        assert isinstance(event(), TelemetryEvent)


class TestProvenanceAndIds:
    def test_provenance_validation(self) -> None:
        with pytest.raises(InvariantViolationError):
            Provenance("ds", "1", "f", 0)
        with pytest.raises(InvariantViolationError):
            Provenance("", "1", "f", 1)

    def test_event_ids_are_deterministic_and_distinct(self) -> None:
        first = telemetry_event_id("lab", "gather/a/logs/x", 1)
        assert first == telemetry_event_id("lab", "gather/a/logs/x", 1)
        assert first != telemetry_event_id("lab", "gather/a/logs/x", 2)
        assert len(first) == 32
        assert aminer_alert_id("lab", 7) == "aminer-lab-7"


class TestScenario:
    def test_host_lookup(self) -> None:
        built = scenario()
        assert built.host_by_ip("10.0.0.20") == DB
        assert built.host_by_ip("10.9.9.9") is None
        assert built.host_named("web-1") == WEB
        assert built.host_named("nope") is None

    def test_rejects_duplicate_hosts(self) -> None:
        with pytest.raises(InvariantViolationError, match="more than once"):
            Scenario("lab", scenario().window, (WEB, WEB))


class TestFrozen:
    def test_freeze_and_thaw_round_trip(self) -> None:
        value = {"a": [1, {"b": None}], "c": "x"}
        assert thaw(freeze(value)) == value

    def test_freeze_rejects_non_json(self) -> None:
        with pytest.raises(TypeError):
            freeze({"a": object()})
