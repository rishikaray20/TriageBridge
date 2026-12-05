"""Model registry loading and the adapter factory."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from tests.unit.adapters.llm_fixtures import ScriptedServer, echo_openai
from triagebench.adapters.llm.models_config import (
    ModelProfile,
    Provider,
    SizeBand,
    build_chat_model,
    load_model_registry,
)
from triagebench.adapters.llm.ollama import OllamaChatModel
from triagebench.adapters.llm.openai_compatible import OpenAICompatibleChatModel
from triagebench.bootstrap.settings import LlmSettings
from triagebench.domain.errors import ConfigurationError, InvariantViolationError
from triagebench.domain.llm import ChatMessage, GenerationParams

pytestmark = pytest.mark.unit

REAL = Path(__file__).resolve().parents[3] / "config" / "models.yaml"

MINIMAL = """
version: 1
default_small: a:1b
defaults: {num_ctx: 4096}
models:
  - {name: a:1b, family: fam, band: 3-4b, approx_size_gb: 1.0, params: {think: true}}
  - {name: b:8b, family: other, band: 7-9b, approx_size_gb: 5.0,
     provider: openai_compatible, capabilities: [tools]}
"""


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "models.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_real_registry_has_three_bands_two_families_and_default() -> None:
    registry = load_model_registry(REAL)
    default = registry.default()
    assert default.name == "llama3.2:3b"
    assert default.pulled
    assert default.params == GenerationParams(
        temperature=0.0, num_ctx=8192, max_tokens=1024, think=False
    )
    bands = {profile.band for profile in registry.profiles}
    assert bands == set(SizeBand)
    for band in SizeBand:
        families = {p.family for p in registry.profiles if p.band is band}
        assert len(families) >= 2
    assert {p.name for p in registry.profiles if p.pulled} == {
        "llama3.2:1b",
        "qwen3:1.7b",
        "llama3.2:3b",
        "qwen3:4b",
    }
    fits = {SizeBand.TINY, SizeBand.SMALL}
    assert all(p.fits_this_machine == (p.band in fits) for p in registry.profiles)
    assert all(p.supports_tools for p in registry.profiles)
    assert not any(name.startswith("gemma3") for name in registry.names())


def test_defaults_and_overrides_merge(tmp_path: Path) -> None:
    registry = load_model_registry(_write(tmp_path, MINIMAL))
    first = registry.get("a:1b")
    assert first.params == GenerationParams(num_ctx=4096, think=True)
    assert first.provider is Provider.OLLAMA
    assert not first.supports_tools
    assert registry.get("b:8b").provider is Provider.OPENAI_COMPATIBLE


def test_unknown_model_lists_known_ones(tmp_path: Path) -> None:
    registry = load_model_registry(_write(tmp_path, MINIMAL))
    with pytest.raises(ConfigurationError, match=r"unknown model 'zz'; known models: a:1b, b:8b"):
        registry.get("zz")


@pytest.mark.parametrize(
    "text",
    [
        "version: 2\ndefault_small: a\nmodels: []",
        MINIMAL.replace("default_small: a:1b", "default_small: nope"),
        MINIMAL.replace("b:8b", "a:1b"),
        MINIMAL.replace("band: 3-4b", "band: huge"),
        MINIMAL.replace("think: true", "bogus: 1"),
        MINIMAL.replace("approx_size_gb: 1.0", "approx_size_gb: -1"),
        MINIMAL.replace("defaults: {num_ctx: 4096}", "defaults: {temperature: 9}"),
        "models: [unclosed",
    ],
)
def test_invalid_files_are_configuration_errors(tmp_path: Path, text: str) -> None:
    with pytest.raises(ConfigurationError):
        load_model_registry(_write(tmp_path, text))


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="cannot read"):
        load_model_registry(tmp_path / "absent.yaml")


def test_profile_invariants() -> None:
    with pytest.raises(InvariantViolationError):
        ModelProfile(
            "", "f", SizeBand.SMALL, Provider.OLLAMA, 1.0, (), False, True, GenerationParams()
        )


def test_factory_builds_ollama_adapter(tmp_path: Path) -> None:
    profile = load_model_registry(_write(tmp_path, MINIMAL)).get("a:1b")
    model = build_chat_model(profile, LlmSettings())
    assert isinstance(model, OllamaChatModel)
    assert model.default_params == profile.params
    assert "localhost:11434" in repr(model)


def test_factory_refuses_disabled_openai_compatible(tmp_path: Path) -> None:
    profile = load_model_registry(_write(tmp_path, MINIMAL)).get("b:8b")
    with pytest.raises(ConfigurationError, match="openai_compatible_enabled"):
        build_chat_model(profile, LlmSettings())


def test_factory_builds_enabled_openai_compatible(tmp_path: Path) -> None:
    profile = load_model_registry(_write(tmp_path, MINIMAL)).get("b:8b")
    settings = LlmSettings(openai_compatible_enabled=True, openai_compatible_api_key_env="K")
    server = ScriptedServer(default=echo_openai)
    model = build_chat_model(
        profile, settings, transport=httpx.MockTransport(server), environ={"K": "secret-k"}
    )
    assert isinstance(model, OpenAICompatibleChatModel)
    model.complete([ChatMessage.user("hi")])
    assert server.requests[0].headers["authorization"] == "Bearer secret-k"
    assert str(server.requests[0].url) == "http://localhost:8080/v1/chat/completions"
