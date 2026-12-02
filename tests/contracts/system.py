"""Behaviour every `CheckpointStore` must show."""

from __future__ import annotations

from triagebench.ports.system import CheckpointStore


class CheckpointStoreContract:
    """Subclass and provide a `store` fixture."""

    def test_mark_and_query(self, store: CheckpointStore) -> None:
        assert not store.is_done("ns", "k")
        store.mark_done("ns", "k")
        store.mark_done("ns", "k")
        assert store.is_done("ns", "k")
        assert not store.is_done("other", "k")

    def test_reset_is_per_namespace(self, store: CheckpointStore) -> None:
        store.mark_done("ns", "k")
        store.mark_done("keep", "k")
        store.reset("ns")
        store.reset("never-used")
        assert not store.is_done("ns", "k")
        assert store.is_done("keep", "k")
