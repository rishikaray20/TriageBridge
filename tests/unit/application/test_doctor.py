from __future__ import annotations

import pytest

from triagebench.application.doctor import EnvironmentDoctor, needs_healthy_environment
from triagebench.domain.experiment import AlertSet
from triagebench.ports.system import CheckState, DoctorCheck

pytestmark = pytest.mark.unit


class StaticProbe:
    def __init__(self, check: DoctorCheck) -> None:
        self._check = check
        self.calls = 0

    def check(self) -> DoctorCheck:
        self.calls += 1
        return self._check


def probe(name: str, state: CheckState) -> StaticProbe:
    return StaticProbe(
        DoctorCheck(name, state, "detail", "" if state is CheckState.PASS else "fix")
    )


def test_doctor_runs_every_probe_once_in_order() -> None:
    probes = [probe("memory", CheckState.PASS), probe("ollama", CheckState.WARN)]
    report = EnvironmentDoctor(probes).diagnose()
    assert [check.name for check in report.checks] == ["memory", "ollama"]
    assert [p.calls for p in probes] == [1, 1]


def test_warnings_pass_failures_do_not() -> None:
    warn = EnvironmentDoctor([probe("a", CheckState.WARN)]).diagnose()
    assert warn.passed
    assert warn.failures == ()
    fail = EnvironmentDoctor([probe("a", CheckState.PASS), probe("b", CheckState.FAIL)]).diagnose()
    assert not fail.passed
    assert [check.name for check in fail.failures] == ["b"]


@pytest.mark.parametrize(
    ("alert_set", "models", "expected"),
    [
        (AlertSet.DEV_SAMPLE, ["none", "severity-k3"], False),
        (AlertSet.DEV_SAMPLE, ["none", "llama3.2:3b"], True),
        (AlertSet.TEST_SAMPLE, ["none"], True),
    ],
)
def test_llm_and_test_runs_need_a_healthy_environment(
    alert_set: AlertSet, models: list[str], expected: bool
) -> None:
    assert needs_healthy_environment(alert_set, models, ["llama3.2:3b", "qwen3:1.7b"]) is expected
