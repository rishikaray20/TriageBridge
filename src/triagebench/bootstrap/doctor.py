"""Wires the environment doctor's probes from settings (kept out of the container's body)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import httpx

from triagebench.adapters.system.doctor import (
    GIB,
    MemoryProbe,
    OllamaProbe,
    OllamaStatus,
    OpenSearchHealthProbe,
    WslMemoryCapProbe,
    available_memory_bytes,
)
from triagebench.application.doctor import EnvironmentDoctor
from triagebench.bootstrap.settings import Settings


def build_doctor(
    settings: Settings, client_for: Callable[[str], httpx.Client]
) -> EnvironmentDoctor:
    """The doctor with memory, WSL-cap, OpenSearch and Ollama probes.

    `client_for(base_url)` returns a pooled client that the caller closes.
    """
    doctor = settings.doctor
    ollama = OllamaStatus(client_for(settings.llm.ollama_url))
    wslconfig = doctor.wslconfig_path or Path.home() / ".wslconfig"
    return EnvironmentDoctor(
        (
            MemoryProbe(
                int(doctor.min_available_gb * GIB), available_memory_bytes, ollama.loaded_bytes
            ),
            WslMemoryCapProbe(wslconfig, int(doctor.max_wsl_memory_gb * GIB)),
            OpenSearchHealthProbe(client_for(settings.opensearch.url)),
            OllamaProbe(ollama),
        )
    )
