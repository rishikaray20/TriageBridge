"""Jinja2 prompt renderer: versioning, strictness, golden files and the leakage denylist.

Regenerate golden files with `TB_UPDATE_GOLDEN=1 uv run python -m pytest -m unit
tests/unit/adapters/test_prompts.py`.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.builders import DB, alert
from triagebench.adapters.prompts.jinja import JinjaPromptRenderer
from triagebench.application.strategies.alert_view import alert_variables
from triagebench.domain.alert import Alert, SourceSystem
from triagebench.domain.errors import ConfigurationError

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
PROMPTS = ROOT / "prompts"
GOLDEN = ROOT / "tests" / "golden" / "prompts"
UPDATE = os.environ.get("TB_UPDATE_GOLDEN") == "1"

SCENARIOS = (
    "russellmitchell", "fox", "harrison", "santos", "shaw", "wardbeck", "wheeler", "wilson",
)  # fmt: skip
DATASETS = ("AIT", "AIT-LDS", "AIT-ADS", "alert data set", "log data set", "Zenodo")
# Attack phase names from data/raw/ait_ads/labels.csv (column `attack`, verified 2026-12-03)
# and docs/labelling.md.
ATTACK_STEPS = (
    "cracking", "dirb", "dnsteal", "network_scans", "privilege_escalation", "reverse_shell",
    "service_scans", "service_stop", "webshell", "wpscan",
)  # fmt: skip
DENYLIST = SCENARIOS + DATASETS + ATTACK_STEPS


def _pattern(term: str) -> re.Pattern[str]:
    parts = re.split(r"[ _-]", term)
    return re.compile(r"\b" + r"[ _-]?".join(map(re.escape, parts)) + r"\b", re.IGNORECASE)


PATTERNS = tuple(_pattern(term) for term in DENYLIST)


def leaks(text: str) -> list[str]:
    """Denylisted terms found in `text`."""
    return [p.pattern for p in PATTERNS if p.search(text)]


def _alerts() -> list[Alert]:
    rich = alert(
        "x-1",
        rule_id="31101",
        groups=("web", "accesslog", "attack"),
        description="Web server 400 error code.",
    )
    raw = {
        "full_log": '10.9.9.9 - - "GET /admin HTTP/1.1" 404 210 "-" "curl/8"',
        "location": "/var/log/apache2/access.log",
        "data": {"srcip": "10.9.9.9", "url": "/admin", "alert": {"metadata": {"x": "y"}}},
        "rule": {"mitre": {"technique": ["Active Scanning"]}},
    }
    suricata = alert(
        "x-2",
        groups=("ids", "suricata"),
        host=DB,
        source=SourceSystem.SURICATA,
        description="Suricata: Alert - ET INFO test signature",
    )
    return [alert(), _replace_raw(rich, raw), suricata]


def _replace_raw(base: Alert, raw: Mapping[str, object]) -> Alert:
    return replace(base, raw=raw)


STEP = {
    "step": 2, "tool": "logon_timeline", "arguments": '{"user": "root"}', "status": "hit",
    "row_count": 3, "text": "3 logons by root from 10.0.0.5",
}  # fmt: skip


def variables(target: Alert, **overrides: object) -> dict[str, object]:
    """A superset of every template's variables."""
    base: dict[str, object] = {
        **alert_variables(target),
        "max_steps": 8,
        "stop_reason": "answered",
        "error": "decision: Input should be 'dismiss' or 'escalate'",
        "step": 1,
        "tool": "search_events",
        "status": "empty_with_coverage",
        "row_count": 0,
        "truncated": False,
        "text": "no events",
        "notes": [],
        "reason": "loop_detected",
        "last_step": 1,
        "round": 1,
        "questions": 3,
        "messages": ["Coverage is not verified. Call check_coverage for host 'web-1'."],
        "steps": [STEP],
        "proposed_decision": "dismiss",
    }
    base.update(overrides)
    return base


@pytest.fixture(scope="module")
def renderer() -> JinjaPromptRenderer:
    return JinjaPromptRenderer(PROMPTS)


VARIANTS: dict[str, dict[str, object]] = {
    "common/decision@v1#step_budget": {"stop_reason": "step_budget"},
    "common/decision@v1#loop": {"stop_reason": "loop_detected"},
    "common/tool_result@v1#truncated": {"status": "hit", "row_count": 20, "truncated": True},
    "common/tool_result@v2#truncated": {"status": "hit", "row_count": 20, "truncated": True},
    "common/tool_result@v2#notes": {
        "notes": ["host: dropped the IP suffix from 'web-1 (10.0.0.1)'"]
    },
    "common/tool_skipped@v1#budget": {"reason": "step_budget"},
    "challenger/evidence@v1#no_steps": {"steps": []},
}


def _cases(renderer: JinjaPromptRenderer) -> list[tuple[str, str, dict[str, object]]]:
    cases: list[tuple[str, str, dict[str, object]]] = [
        (name, name, {}) for name in renderer.templates()
    ]
    cases += [(key, key.split("#")[0], extra) for key, extra in VARIANTS.items()]
    return cases


def test_every_template_matches_its_golden_file(renderer: JinjaPromptRenderer) -> None:
    mismatched = []
    for key, template, extra in _cases(renderer):
        text = renderer.render(template, variables(_alerts()[1], **extra)).text
        path = GOLDEN / (key.replace("/", "__").replace("@", "_at_").replace("#", "__") + ".txt")
        if UPDATE:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text + "\n", encoding="utf-8", newline="\n")
        elif path.read_text(encoding="utf-8") != text + "\n":
            mismatched.append(key)
    assert not mismatched, f"golden mismatch (set TB_UPDATE_GOLDEN=1 to regenerate): {mismatched}"


def test_rendering_is_deterministic(renderer: JinjaPromptRenderer) -> None:
    for name in renderer.templates():
        first = renderer.render(name, variables(alert()))
        assert renderer.render(name, variables(alert())) == first


def test_rendered_prompts_never_leak_dataset_facts(renderer: JinjaPromptRenderer) -> None:
    for target in _alerts():
        for _, template, extra in _cases(renderer):
            text = renderer.render(template, variables(target, **extra)).text
            assert leaks(text) == [], (template, leaks(text))


def test_template_sources_never_leak_dataset_facts() -> None:
    sources = sorted(PROMPTS.rglob("*.j2"))
    assert sources
    for path in sources:
        assert leaks(path.read_text(encoding="utf-8")) == [], path


def test_denylist_catches_variants() -> None:
    assert leaks("Running WPScan against") == [_pattern("wpscan").pattern]
    assert leaks("privilege escalation and reverse-shell")
    assert leaks("from the AIT-LDS on Zenodo")
    assert leaks("host of the Fox scenario")
    assert not leaks("Firefox waits; aitch")


def test_alert_label_metadata_never_reaches_the_prompt(renderer: JinjaPromptRenderer) -> None:
    text = renderer.render("common/alert", variables(_alerts()[1])).text
    assert "metadata" not in text
    assert "data.srcip: 10.9.9.9" in text
    assert "x-1" not in text


def test_version_is_part_of_the_result(renderer: JinjaPromptRenderer) -> None:
    rendered = renderer.render("react/system", {"max_steps": 3})
    assert rendered.template_version == "react/system@v2"
    assert "at most 3 tool calls" in rendered.text
    assert renderer.render("react/system@v2", {"max_steps": 3}) == rendered
    assert renderer.path_of("react/system") == "react/system.v2.j2"


def test_latest_version_wins_and_pins_resolve(tmp_path: Path) -> None:
    (tmp_path / "g").mkdir()
    (tmp_path / "g" / "t.v1.j2").write_text("one {{ x }}", encoding="utf-8")
    (tmp_path / "g" / "t.v2.j2").write_text("two {{ x }}", encoding="utf-8")
    renderer = JinjaPromptRenderer(tmp_path)
    assert renderer.render("g/t", {"x": 1}).text == "two 1"
    assert renderer.render("g/t@v1", {"x": 1}).text == "one 1"
    assert renderer.templates() == ("g/t@v1", "g/t@v2")
    with pytest.raises(ConfigurationError, match="no version"):
        renderer.render("g/t@v9", {"x": 1})
    with pytest.raises(ConfigurationError, match="no version"):
        renderer.render("g/t@latest", {"x": 1})


@pytest.mark.parametrize(
    ("template", "variables_", "message"),
    [
        ("react/nothing", {}, "unknown prompt"),
        ("react/system", {}, "cannot render"),
    ],
)
def test_errors_are_configuration_errors(
    renderer: JinjaPromptRenderer, template: str, variables_: dict[str, object], message: str
) -> None:
    with pytest.raises(ConfigurationError, match=message):
        renderer.render(template, variables_)


def test_malformed_file_names_and_missing_dir_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="not found"):
        JinjaPromptRenderer(tmp_path / "missing")
    (tmp_path / "Bad.j2").write_text("x", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="does not follow"):
        JinjaPromptRenderer(tmp_path)


def test_no_autoescaping(tmp_path: Path) -> None:
    (tmp_path / "t.v1.j2").write_text("{{ x }}", encoding="utf-8")
    text = JinjaPromptRenderer(tmp_path).render("t", {"x": "<a & 'b'>"}).text
    assert text == "<a & 'b'>"


def test_alert_time_is_rendered_in_utc(renderer: JinjaPromptRenderer) -> None:
    target = alert(at=datetime(2030, 3, 1, 1, tzinfo=UTC))
    assert (
        "time: 2030-03-01T01:00:00+00:00" in renderer.render("common/alert", variables(target)).text
    )
