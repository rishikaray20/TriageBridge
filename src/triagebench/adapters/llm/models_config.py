"""Model registry (`config/models.yaml`) and the factory that builds a `ChatModel` per profile.

pydantic validates the YAML at the edge; callers receive frozen dataclasses.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal, Protocol

import httpx
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from triagebench.adapters.llm.base import DigestingChatModel, RetryPolicy, Timing
from triagebench.adapters.llm.http import JsonHttp
from triagebench.adapters.llm.ollama import OllamaChatModel
from triagebench.adapters.llm.openai_compatible import OpenAICompatibleChatModel
from triagebench.domain.errors import ConfigurationError, InvariantViolationError
from triagebench.domain.llm import GenerationParams


class Provider(StrEnum):
    """Which adapter serves a model."""

    OLLAMA = "ollama"
    OPENAI_COMPATIBLE = "openai_compatible"


class SizeBand(StrEnum):
    """Parameter-count band of a model."""

    TINY = "1-2b"
    SMALL = "3-4b"
    MEDIUM = "7-9b"
    LARGE = "12-14b"


@dataclass(frozen=True, slots=True)
class ModelProfile:
    """One registered model and its default generation parameters."""

    name: str
    family: str
    band: SizeBand
    provider: Provider
    approx_size_gb: float
    capabilities: tuple[str, ...]
    pulled: bool
    fits_this_machine: bool
    params: GenerationParams

    def __post_init__(self) -> None:
        """Require a name and a positive size."""
        if not self.name.strip() or self.approx_size_gb <= 0:
            raise InvariantViolationError("ModelProfile needs a name and a positive size")

    @property
    def supports_tools(self) -> bool:
        """True if the model supports native tool calling."""
        return "tools" in self.capabilities


@dataclass(frozen=True, slots=True)
class ModelRegistry:
    """All registered models, with the default small model."""

    profiles: tuple[ModelProfile, ...]
    default_small: str

    def get(self, name: str) -> ModelProfile:
        """The profile called `name`.

        Raises:
            ConfigurationError: If no model has that name (the message lists known models).
        """
        for profile in self.profiles:
            if profile.name == name:
                return profile
        known = ", ".join(self.names())
        raise ConfigurationError(f"unknown model {name!r}; known models: {known}")

    def names(self) -> tuple[str, ...]:
        """Registered model names, in file order."""
        return tuple(profile.name for profile in self.profiles)

    def default(self) -> ModelProfile:
        """The `default_small` profile."""
        return self.get(self.default_small)


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class _Params(_Strict):
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    seed: int = 0
    num_ctx: int = Field(default=8192, gt=0)
    max_tokens: int = Field(default=1024, gt=0)
    top_p: float | None = Field(default=None, gt=0.0, le=1.0)
    think: bool = False


class _Model(_Strict):
    name: str = Field(min_length=1)
    family: str = Field(min_length=1)
    band: SizeBand
    provider: Provider = Provider.OLLAMA
    approx_size_gb: float = Field(gt=0)
    capabilities: tuple[str, ...] = ()
    pulled: bool = False
    fits_this_machine: bool = False
    params: dict[str, float | int | bool | None] = Field(default_factory=dict)
    source: str = ""


class _File(_Strict):
    version: Literal[1]
    default_small: str
    defaults: _Params = _Params()
    models: list[_Model] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> _File:
        names = [model.name for model in self.models]
        if len(names) != len(set(names)):
            raise ValueError("model names must be unique")
        if self.default_small not in names:
            raise ValueError(f"default_small {self.default_small!r} is not a registered model")
        return self


def load_model_registry(path: Path) -> ModelRegistry:
    """Load and validate `config/models.yaml`.

    Raises:
        ConfigurationError: If the file is missing or invalid.
    """
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        parsed = _File.model_validate(raw)
        profiles = tuple(_profile(model, parsed.defaults) for model in parsed.models)
    except OSError as error:
        raise ConfigurationError(f"cannot read model registry {path}: {error}") from None
    except yaml.YAMLError as error:
        raise ConfigurationError(f"model registry {path} is not valid YAML: {error}") from None
    except ValidationError as error:
        raise ConfigurationError(f"invalid model registry {path}: {error}") from None
    return ModelRegistry(profiles, parsed.default_small)


def _profile(model: _Model, defaults: _Params) -> ModelProfile:
    merged = _Params.model_validate({**defaults.model_dump(), **model.params})
    return ModelProfile(
        name=model.name,
        family=model.family,
        band=model.band,
        provider=model.provider,
        approx_size_gb=model.approx_size_gb,
        capabilities=model.capabilities,
        pulled=model.pulled,
        fits_this_machine=model.fits_this_machine,
        params=GenerationParams(**merged.model_dump()),
    )


class LlmConnectionSettings(Protocol):
    """The `llm` settings section as the factory needs it (`LlmSettings` satisfies this)."""

    @property
    def ollama_url(self) -> str:
        """Ollama base URL."""
        ...

    @property
    def request_timeout_seconds(self) -> float:
        """Per-request timeout."""
        ...

    @property
    def max_retries(self) -> int:
        """Retries after the first attempt."""
        ...

    @property
    def backoff_seconds(self) -> float:
        """First backoff delay; doubles on each retry."""
        ...

    @property
    def openai_compatible_enabled(self) -> bool:
        """Whether OpenAI-compatible backends may be used."""
        ...

    @property
    def openai_compatible_url(self) -> str:
        """Base URL ending in `/v1`."""
        ...

    @property
    def openai_compatible_api_key_env(self) -> str:
        """Name of the environment variable holding the API key."""
        ...


def build_chat_model(
    profile: ModelProfile,
    settings: LlmConnectionSettings,
    *,
    transport: httpx.BaseTransport | None = None,
    environ: Mapping[str, str] | None = None,
    timing: Timing | None = None,
) -> DigestingChatModel:
    """Create the adapter for `profile.provider` (not cached; wrap in `CachedChatModel`).

    Args:
        profile: The registered model.
        settings: The `llm` settings section.
        transport: httpx transport override (tests use `httpx.MockTransport`).
        environ: Environment for the API key (tests); defaults to `os.environ`.
        timing: Injected sleep and clock.

    Raises:
        ConfigurationError: If the provider is OpenAI-compatible but disabled.
    """
    policy = RetryPolicy(
        settings.request_timeout_seconds, settings.max_retries, settings.backoff_seconds
    )
    if profile.provider is Provider.OLLAMA:
        http = _http(settings.ollama_url, policy, "llm-ollama", transport, timing)
        return OllamaChatModel(profile.name, http, profile.params)
    if not settings.openai_compatible_enabled:
        msg = f"model {profile.name!r} needs llm.openai_compatible_enabled=true"
        raise ConfigurationError(msg)
    http = _http(settings.openai_compatible_url, policy, "llm-openai-compatible", transport, timing)
    return OpenAICompatibleChatModel(
        profile.name, http, profile.params, settings.openai_compatible_api_key_env, environ
    )


def _http(
    base_url: str,
    policy: RetryPolicy,
    component: str,
    transport: httpx.BaseTransport | None,
    timing: Timing | None,
) -> JsonHttp:
    client = httpx.Client(base_url=base_url, timeout=policy.timeout_seconds, transport=transport)
    return JsonHttp(client, policy, component, timing)
