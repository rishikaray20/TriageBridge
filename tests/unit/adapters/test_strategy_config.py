"""YAML loaders for strategies and checklists, including the shipped config files."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.fakes_llm import FakeChatModel
from tests.unit.application.strategies.support import PROMPTS, default_tools, wall
from triagebench.adapters.config.checklists import load_checklist
from triagebench.adapters.config.strategies import load_strategy_specs
from triagebench.adapters.prompts.jinja import JinjaPromptRenderer
from triagebench.application.strategies.llm_factory import (
    LLM_KINDS,
    LlmStrategyDeps,
    register_llm_strategies,
)
from triagebench.application.strategies.registry import StrategyRegistry
from triagebench.application.tools.registry import ToolRegistry
from triagebench.domain.errors import ConfigurationError, NotFoundError
from triagebench.domain.llm import GenerationParams
from triagebench.domain.telemetry import EventDataset

pytestmark = pytest.mark.unit

CONFIG = Path(__file__).resolve().parents[3] / "config"
TOOL_NAMES = (
    "search_events", "count_events", "entity_timeline", "logon_timeline", "process_tree",
    "related_alerts", "check_coverage", "enrich_entity",
)  # fmt: skip
LLM_STRATEGIES = (
    "direct_prompt", "react", "self_consistency", "self_refine", "cove",
    "evidence_sufficient", "evidence_sufficient_challenger",
    # E3 ablations (docs/notes/ablations.md)
    "react_coverage_blind", "evidence_sufficient_no_negative_rule",
    "evidence_sufficient_gate_no_negative_rule", "react_no_coverage_tool",
    "evidence_sufficient_no_coverage_tool", "evidence_sufficient_same_context",
)  # fmt: skip


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "f.yaml"
    path.write_text(text, encoding="utf-8")
    return path


class TestShippedFiles:
    def test_strategies_file_builds_every_llm_strategy(self) -> None:
        specs = load_strategy_specs(CONFIG / "strategies.yaml")
        assert tuple(s.name for s in specs if s.kind in LLM_KINDS) == LLM_STRATEGIES
        deps = LlmStrategyDeps(
            chat_model=lambda name: FakeChatModel(name=name),
            tools=ToolRegistry(default_tools()),
            renderer=JinjaPromptRenderer(PROMPTS),
            checklist=load_checklist(CONFIG / "checklists.yaml", TOOL_NAMES),
            params=GenerationParams(),
            clock=lambda: 0.0,
            wall_clock=wall,
        )
        registry = StrategyRegistry(specs)
        register_llm_strategies(registry, deps)
        for name in LLM_STRATEGIES:
            strategy = registry.build(name, "qwen3:4b")
            assert (strategy.name, strategy.model) == (name, "qwen3:4b")

    def test_checklist_file_is_versioned_and_covers_observed_groups(self) -> None:
        checklist = load_checklist(CONFIG / "checklists.yaml", TOOL_NAMES)
        assert checklist.version == 1
        assert "check_coverage" not in checklist.positive_evidence_tools
        assert "related_alerts" not in checklist.positive_evidence_tools
        observed = {"web", "accesslog", "attack", "ids", "suricata", "dovecot", "sshd", "pam"}
        assert observed <= set(checklist.groups)
        web = checklist.requirements_for(["web", "accesslog", "attack"])
        assert web.sources == (EventDataset.APACHE_ACCESS,)


class TestStrategyLoader:
    def test_minimal_file(self, tmp_path: Path) -> None:
        path = _write(
            tmp_path,
            "version: 1\nstrategies:\n  - {name: a, kind: react, params: {max_steps: 2}}\n",
        )
        (spec,) = load_strategy_specs(path)
        assert (spec.name, spec.kind, dict(spec.params)) == ("a", "react", {"max_steps": 2})

    @pytest.mark.parametrize(
        "text",
        [
            "version: 1\nstrategies:\n  - {name: A, kind: react}\n",
            "version: 1\nstrategies:\n  - {name: a, kind: react, extra: 1}\n",
            "strategies: []\n",
            "version: 1\nstrategies:\n  - {name: a, kind: react}\n  - {name: a, kind: cove}\n",
            "version: 1\nstrategies: [\n",
        ],
    )
    def test_malformed_files(self, tmp_path: Path, text: str) -> None:
        with pytest.raises(ConfigurationError):
            load_strategy_specs(_write(tmp_path, text))

    def test_missing_file(self, tmp_path: Path) -> None:
        with pytest.raises(NotFoundError):
            load_strategy_specs(tmp_path / "none.yaml")


class TestChecklistLoader:
    GOOD = (
        "version: 2\npositive_evidence_tools: [search_events]\n"
        "groups:\n  sshd:\n    sources: [system.auth]\n"
        "    checks:\n      - {tool: search_events, source: system.auth}\n"
        "  default:\n    checks: [{tool: search_events}]\n"
    )

    def test_loads(self, tmp_path: Path) -> None:
        checklist = load_checklist(_write(tmp_path, self.GOOD))
        required = checklist.requirements_for(["sshd"])
        assert required.sources == (EventDataset.AUTH,)
        assert required.checks[0].source is EventDataset.AUTH
        assert checklist.version == 2

    def test_unknown_tool(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigurationError, match="unknown tools"):
            load_checklist(_write(tmp_path, self.GOOD), known_tools=["other"])

    @pytest.mark.parametrize(
        "text",
        [
            "version: 1\npositive_evidence_tools: [a]\ngroups: {g: {}}\n",
            "version: 1\npositive_evidence_tools: []\ngroups: {default: {}}\n",
            "version: 1\npositive_evidence_tools: [a]\ngroups: {default: {sources: [x.y]}}\n",
        ],
    )
    def test_malformed(self, tmp_path: Path, text: str) -> None:
        with pytest.raises(ConfigurationError):
            load_checklist(_write(tmp_path, text))
