"""ReAct against real Ollama, the live SIEM and one dev-sample alert (marker `llm`).

Skipped when Ollama or OpenSearch is unreachable, unless `TB_REQUIRE_LLM=1` makes that a
failure. Uses the smallest configured model and an isolated response cache and ledger.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest

from tests.fakes_ledger import InMemoryLedgerStore
from triagebench.bootstrap.container import Container
from triagebench.bootstrap.settings import Settings
from triagebench.domain.ledger import EntryKind
from triagebench.domain.triage import TriageDecision
from triagebench.ports.strategy import RunContext

pytestmark = pytest.mark.llm


def _reachable(url: str) -> bool:
    try:
        return httpx.get(url, timeout=5.0).status_code == httpx.codes.OK
    except httpx.HTTPError:
        return False


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Settings with a throwaway cache; skip (or fail) if the backends are down."""
    base = Settings()
    up = _reachable(f"{base.llm.ollama_url}/api/version") and _reachable(base.opensearch.url)
    if not up:
        if os.environ.get("TB_REQUIRE_LLM") == "1":
            pytest.fail("Ollama or OpenSearch is unreachable but TB_REQUIRE_LLM=1")
        pytest.skip("Ollama or OpenSearch is unreachable")
    paths = base.paths.model_copy(update={"llm_cache": tmp_path / "llm.sqlite"})
    return Settings(paths=paths)


def test_react_triages_a_dev_sample_alert(settings: Settings) -> None:
    manifest = json.loads(settings.paths.splits_manifest.read_text(encoding="utf-8"))
    sample = manifest["dev_sample"]
    alert_id = sorted(sample["alert_ids"])[0]
    store = InMemoryLedgerStore()
    with Container(settings) as container:
        model = container.model_registry.default().name
        alert = container.alert_store.get_alert(sample["scenario"], alert_id)
        strategy = container.strategy_registry.build("react", model)
        outcome = strategy.triage(alert, RunContext("llm-test", store.open("llm-test")))
    assert outcome.decision in set(TriageDecision)
    assert outcome.model == model
    entries = list(store.entries("memory://llm-test"))
    kinds = {entry.kind for entry in entries}
    assert EntryKind.MODEL_TURN in kinds
    assert entries[-1].kind is EntryKind.DECISION
    assert store.verify("memory://llm-test").valid
