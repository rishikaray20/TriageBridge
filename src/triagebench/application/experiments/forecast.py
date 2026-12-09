"""Which pending pairs the response cache will answer (ADR 0021).

The LLM response cache is keyed by model, messages and parameters. With temperature 0 and
fixed seeds, a (config, alert) pair that already completed under the same prompts,
configs, tool schemas and model digest sends exactly the same requests again, so a rerun
costs only its tool queries. The forecast predicts that from the results store: a pair
is cached when some experiment holds a completed (non-retryable) record of the same
`config_id` and alert whose run had the same `response_fingerprint` as now.

Limitation: experiment-wide flags (e.g. strict arguments) are not in the fingerprint; a
strict-argument rerun of a lenient pair is predicted cached although later turns differ.
"""

from __future__ import annotations

from triagebench.domain.experiment import DecisionRecord, EnvironmentCapture
from triagebench.ports.experiments import ResultsStore

# Seconds a fully cached pair takes (tool queries only). E0b measured 0.2 to 4.6 s for
# replayed evidence_sufficient pairs (docs/notes/phase3_dev_pilot.md); 5 s is the ceiling.
CACHED_SECONDS_PER_ALERT = 5.0


def invocation_of(run_id: str) -> str:
    """The runner invocation id of a ledger run id `<invocation>-<config_id>`."""
    return run_id.rsplit("-", 1)[0]


class CacheForecast:
    """Predicts response-cache hits from stored records and the current environment."""

    def __init__(self, results: ResultsStore, current: EnvironmentCapture) -> None:
        """Index every completed pair whose run matches the current environment."""
        self._current = current
        self._cached: set[tuple[str, str]] = set()
        for experiment_id in results.experiments():
            self._index(results, experiment_id)

    def is_cached(self, config_id: str, alert_id: str) -> bool:
        """True if the pair's requests are already in the response cache."""
        return (config_id, alert_id) in self._cached

    def _index(self, results: ResultsStore, experiment_id: str) -> None:
        captures = results.environments_by_run(experiment_id)
        for record in results.records(experiment_id):
            capture = captures.get(invocation_of(record.run_id))
            if capture is not None and self._replayable(record, capture):
                self._cached.add((record.config_id, record.alert_id))

    def _replayable(self, record: DecisionRecord, capture: EnvironmentCapture) -> bool:
        if record.retryable:
            return False
        model = record.model
        return capture.response_fingerprint(model) == self._current.response_fingerprint(model)
