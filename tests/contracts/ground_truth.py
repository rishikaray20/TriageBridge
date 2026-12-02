"""Behaviour every `GroundTruthRepository` must show (LSP; reused by fakes and adapters)."""

from __future__ import annotations

import dataclasses

from tests.builders import label
from triagebench.ports.ground_truth import GroundTruthRepository


class GroundTruthRepositoryContract:
    """Subclass and provide a `repository` fixture."""

    def test_save_get_and_iterate(self, repository: GroundTruthRepository) -> None:
        saved = repository.save_labels([label("b", attack=False), label("a", attack=True)])
        assert saved == 2
        assert repository.get_label("m-v1", "a") == label("a", attack=True)
        assert repository.get_label("other", "a") is None
        assert [x.alert_id for x in repository.iter_labels("m-v1", "lab")] == ["a", "b"]
        assert list(repository.iter_labels("m-v1", "elsewhere")) == []

    def test_methods_are_independent(self, repository: GroundTruthRepository) -> None:
        repository.save_labels([label("a", attack=True), label("a", attack=False, method="t-v1")])
        first = repository.get_label("m-v1", "a")
        second = repository.get_label("t-v1", "a")
        assert first is not None
        assert second is not None
        assert (first.is_attack, second.is_attack) == (True, False)

    def test_save_replaces(self, repository: GroundTruthRepository) -> None:
        repository.save_labels([label("a", attack=False)])
        repository.save_labels([dataclasses.replace(label("a", attack=True), technique="T1")])
        stored = repository.get_label("m-v1", "a")
        assert stored is not None
        assert (stored.is_attack, stored.technique) == (True, "T1")

    def test_delete(self, repository: GroundTruthRepository) -> None:
        repository.save_labels([label("a", attack=True), label("a", attack=True, method="t-v1")])
        assert repository.delete_labels("m-v1", "lab") == 1
        assert repository.get_label("m-v1", "a") is None
        assert repository.get_label("t-v1", "a") is not None
