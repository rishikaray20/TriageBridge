"""`AlertSetSource` over the frozen alert lists (ids and scenarios only, never labels).

The dev sample is the whole frozen dev sample in the shared run order
(`application.runs.sample_order`), so `limit: N` in a spec means the same first N alerts as
`tb triage sample --n N`. The test sample is a JSON file written once by the label-aware
builder in `evaluation` (ADR 0019): `{"name", "seed", "method", "alerts": [{"scenario",
"alert_id"}]}`; only its pairs are read here.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from triagebench.application.runs import SplitVerifier, sample_order
from triagebench.domain.errors import ExternalServiceError, IntegrityError, NotFoundError
from triagebench.domain.experiment import AlertSet, canonical_hash

type AlertPairs = tuple[tuple[str, str], ...]


def _pairs(body: object, path: Path) -> AlertPairs:
    if not isinstance(body, dict) or not isinstance(body.get("alerts"), list):
        msg = f"test sample {path} has no 'alerts' list"
        raise IntegrityError(msg)
    pairs: list[tuple[str, str]] = []
    for item in body["alerts"]:
        if not isinstance(item, dict):
            msg = f"test sample {path}: every alert must be an object"
            raise IntegrityError(msg)
        scenario, alert_id = item.get("scenario"), item.get("alert_id")
        if not isinstance(scenario, str) or not isinstance(alert_id, str):
            msg = f"test sample {path}: alert entries need 'scenario' and 'alert_id' strings"
            raise IntegrityError(msg)
        pairs.append((scenario, alert_id))
    if not pairs or len(set(pairs)) != len(pairs):
        msg = f"test sample {path} is empty or repeats an alert"
        raise IntegrityError(msg)
    return tuple(pairs)


class FrozenAlertSets:
    """Dev sample from the verified split manifest; test sample from its JSON file."""

    def __init__(self, splits: SplitVerifier, test_sample_path: Path) -> None:
        """Wire the split guard (manifest provider) and the test-sample file location."""
        self._splits = splits
        self._test_sample_path = test_sample_path

    def alert_ids(self, alert_set: AlertSet) -> AlertPairs:
        """`(scenario, alert id)` pairs in run order.

        Raises:
            NotFoundError: If the test sample has not been built yet.
            IntegrityError: If the test-sample file is malformed.
            SplitChangedError: (from the split guard) If the frozen splits changed.
        """
        if alert_set is AlertSet.DEV_SAMPLE:
            manifest = self._splits.verify()
            ids = sample_order(manifest, len(manifest.dev_sample_alert_ids))
            return tuple((manifest.dev_sample_scenario, alert_id) for alert_id in ids)
        return self._test_sample()

    def content_hash(self, alert_set: AlertSet) -> str:
        """SHA-256 of the canonical JSON list of `[scenario, alert id]` pairs."""
        return canonical_hash([list(pair) for pair in self.alert_ids(alert_set)])

    def _test_sample(self) -> AlertPairs:
        path = self._test_sample_path
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError as error:
            msg = f"the test sample has not been built yet ({path} is missing)"
            raise NotFoundError(msg) from error
        except OSError as error:
            msg = f"cannot read test sample {path}: {error}"
            raise ExternalServiceError(msg) from error
        try:
            body: object = json.loads(text)
        except json.JSONDecodeError as error:
            msg = f"test sample {path} is not valid JSON: {error}"
            raise IntegrityError(msg) from error
        return _pairs(body, path)

    def write_test_sample(self, document: dict[str, object]) -> str:
        """Write the test sample once (ADR 0019) and return the file's SHA-256.

        Raises:
            IntegrityError: If the document is malformed or a test sample already exists.
            ExternalServiceError: If the file cannot be written.
        """
        path = self._test_sample_path
        _pairs(document, path)
        text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
        try:
            with path.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        except FileExistsError as error:
            msg = f"a test sample already exists at {path}; it is written once and never replaced"
            raise IntegrityError(msg) from error
        except OSError as error:
            msg = f"cannot write test sample {path}: {error}"
            raise ExternalServiceError(msg) from error
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
