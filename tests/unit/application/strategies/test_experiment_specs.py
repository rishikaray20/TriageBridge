"""The shipped experiment specs (`experiments/*.yaml`) parse and build through the factories.

Each spec is read with plain `yaml.safe_load` (independent of the runner's parser); every
config must name a strategy of `config/strategies.yaml`, a registered model (or `none`), and
overrides the strategy's factory accepts: each variant is built with `StrategyRegistry.variant`
through the real LLM and classical factories, wired to fakes.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml

from tests.builders import T0
from tests.fakes_baselines import FixedScoreClassifier, InMemoryAlertSearch
from tests.fakes_llm import FakeChatModel
from tests.unit.application.strategies.support import PROMPTS, default_tools, wall
from triagebench.adapters.config.checklists import load_checklist
from triagebench.adapters.prompts.jinja import JinjaPromptRenderer
from triagebench.application.baselines.features import FeatureSchema
from triagebench.application.strategies.classical.factories import (
    ClassicalDeps,
    register_classical_strategies,
)
from triagebench.application.strategies.llm_factory import (
    LLM_KINDS,
    LlmStrategyDeps,
    register_llm_strategies,
)
from triagebench.application.strategies.registry import StrategyRegistry, StrategySpec
from triagebench.application.tools.defaults import TOOL_NAMES
from triagebench.application.tools.registry import ToolRegistry
from triagebench.domain.llm import GenerationParams
from triagebench.ports.classifier import AlertClassifier

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[4]
EXPERIMENTS = ROOT / "experiments"
CONFIG = ROOT / "config"
SPEC_KEYS = {
    "name", "description", "alert_set", "limit", "models", "seeds", "temperatures", "flags",
    "max_attempts", "default_seconds_per_alert", "configs",
}  # fmt: skip
REQUIRED_KEYS = {"name", "description", "alert_set", "models", "configs"}
CONFIG_KEYS = {"strategy", "label", "overrides", "models", "seeds", "temperatures"}
NO_MODEL = "none"
SPEC_FILES = sorted(EXPERIMENTS.glob("*.yaml"))
SCHEMA = FeatureSchema(
    rule_ids=("5710",), hosts=("web-1",), groups=("sshd",), related_window=timedelta(hours=1)
)


# YAML documents are untyped JSON; the tests check their shape explicitly.
type _Json = dict[str, Any]


def _load(path: Path) -> _Json:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), path
    return data


def _configs(spec: _Json) -> list[_Json]:
    configs = spec["configs"]
    assert isinstance(configs, list)
    assert configs
    return configs


def _strategy_specs() -> list[StrategySpec]:
    raw = _load(CONFIG / "strategies.yaml")["strategies"]
    assert isinstance(raw, list)
    return [
        StrategySpec(e["name"], e["kind"], e.get("params") or {}, e.get("description", ""))
        for e in raw
    ]


def _model_registry() -> dict[str, _Json]:
    models = _load(CONFIG / "models.yaml")["models"]
    assert isinstance(models, list)
    return {entry["name"]: entry for entry in models}


def _classifier() -> AlertClassifier:
    metadata: dict[str, object] = {
        "feature_schema": SCHEMA.to_dict(),
        "severity_tuning": {"k": 7, "table": []},
    }
    return FixedScoreClassifier(SCHEMA.feature_names, metadata, lambda _row: 0.5)


def _registry() -> StrategyRegistry:
    registry = StrategyRegistry(_strategy_specs())
    deps = LlmStrategyDeps(
        chat_model=lambda name: FakeChatModel(name=name),
        tools=ToolRegistry(default_tools()),
        renderer=JinjaPromptRenderer(PROMPTS),
        checklist=load_checklist(CONFIG / "checklists.yaml", TOOL_NAMES),
        params=GenerationParams(),
        clock=lambda: 0.0,
        wall_clock=wall,
    )
    register_llm_strategies(registry, deps)
    classifier = _classifier()
    register_classical_strategies(
        registry,
        ClassicalDeps(
            alert_search=InMemoryAlertSearch(()),
            load_classifier=lambda _ref: classifier,
            severity_k=lambda: 7,
            now=lambda: T0,
        ),
    )
    return registry


def _models(spec: _Json, config: _Json) -> Sequence[str]:
    models = config.get("models", spec["models"])
    assert isinstance(models, list)
    assert models
    return models


def test_all_experiments_are_present() -> None:
    assert [p.stem for p in SPEC_FILES] == [
        "e0_dev_timing",
        "e0b_dev_gate_pilot",
        "e0r_dev_retiming",
        "e1_published_baselines",
        "e2_evidence_sufficient",
        "e3_ablations",
        "e3_ablations_strict_args",
        "e4_classical",
        "e5_cost_latency",
        "t1_confirmatory",
    ]


@pytest.mark.parametrize("path", SPEC_FILES, ids=lambda p: p.stem)
def test_spec_shape(path: Path) -> None:
    spec = _load(path)
    assert REQUIRED_KEYS <= set(spec) <= SPEC_KEYS
    assert spec["name"] == path.stem
    # Only the pre-registered `t*` specs may use the test sample (ADR 0019).
    expected_set = "test_sample" if path.stem.startswith("t") else "dev_sample"
    assert spec["alert_set"] == expected_set
    assert spec.get("seeds", [0]) == [0]
    flags = spec.get("flags")
    assert isinstance(flags, dict)
    assert isinstance(flags.get("lenient_arguments"), bool)
    labels = []
    for config in _configs(spec):
        assert {"strategy"} <= set(config) <= CONFIG_KEYS, config
        assert isinstance(config.get("overrides", {}), dict)
        labels.append(config.get("label", config["strategy"]))
    assert len(labels) == len(set(labels)), "labels must be unique within an experiment"


@pytest.mark.parametrize("path", SPEC_FILES, ids=lambda p: p.stem)
def test_spec_references_configured_strategies_and_models(path: Path) -> None:
    spec = _load(path)
    strategies = {s.name: s.kind for s in _strategy_specs()}
    models = _model_registry()
    for config in _configs(spec):
        kind = strategies.get(str(config["strategy"]))
        assert kind is not None, config["strategy"]
        for model in _models(spec, config):
            if kind in LLM_KINDS:
                assert model in models, model
                assert models[model]["fits_this_machine"] is True, model
            else:
                assert model == NO_MODEL, (config["strategy"], model)


@pytest.mark.parametrize("path", SPEC_FILES, ids=lambda p: p.stem)
def test_every_variant_builds_through_the_factories(path: Path) -> None:
    spec = _load(path)
    registry = _registry()
    for config in _configs(spec):
        name = str(config["strategy"])
        label = str(config.get("label", ""))
        overrides = config.get("overrides", {})
        assert isinstance(overrides, dict)
        for model in _models(spec, config):
            strategy = registry.variant(name, model, overrides, label)
            assert strategy.name == (label or name)
            if registry.spec(name).kind in LLM_KINDS:
                assert strategy.model == model


def test_e5_covers_every_pulled_small_model_that_fits() -> None:
    expected = {
        name
        for name, entry in _model_registry().items()
        if entry["fits_this_machine"] is True
        and entry["pulled"] is True
        and entry["band"] in {"1-2b", "3-4b"}
    }
    assert set(_load(EXPERIMENTS / "e5_cost_latency.yaml")["models"]) == expected


def test_strict_args_file_only_differs_in_the_flag() -> None:
    strict = _load(EXPERIMENTS / "e3_ablations_strict_args.yaml")
    lenient = _load(EXPERIMENTS / "e3_ablations.yaml")
    assert strict["flags"] == {"lenient_arguments": False}
    assert lenient["flags"] == {"lenient_arguments": True}
    lenient_strategies = {c["strategy"] for c in _configs(lenient)}
    assert {c["strategy"] for c in _configs(strict)} <= lenient_strategies
    for key in ("models", "limit", "seeds", "alert_set"):
        assert strict[key] == lenient[key]


def test_confirmatory_spec_matches_the_preregistered_matrix() -> None:
    spec = _load(EXPERIMENTS / "t1_confirmatory.yaml")
    assert "limit" not in spec
    pairs: set[tuple[str, str]] = set()
    for config in _configs(spec):
        models = config["models"] if "models" in config else spec["models"]
        assert isinstance(models, list)
        pairs.update((config["strategy"], model) for model in models)
    llama = {
        "evidence_sufficient", "react", "self_refine", "cove", "self_consistency",
        "evidence_sufficient_challenger",
    }  # fmt: skip
    expected = {(s, "llama3.2:3b") for s in llama}
    expected |= {("evidence_sufficient", "qwen3:1.7b"), ("react", "qwen3:1.7b")}
    assert pairs == expected
