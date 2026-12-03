"""Alert features for the GBDT baseline, shared by training and inference (ADR 0016).

Features of one alert (column order is fixed):

- `rule_id`, `host`: categorical codes. Codes index a sorted vocabulary built from the
  training alerts; values seen fewer than `min_count` times in training, and values never
  seen, get code 0 (the "other" bucket).
- `level`: the Wazuh rule level, NaN when the alert has none (LightGBM's missing value).
- `hour_of_day`: UTC hour of the alert time (0-23).
- `related_alerts`: the number of alerts of the same scenario on the same host whose time
  lies in the half-open window `[t - W, t)` before the alert time `t` (`W` is the related
  window, 60 minutes by default). The alert itself and alerts at exactly `t` are not
  counted, and nothing after `t` is used. Inference asks the SIEM through `AlertSearch`;
  training counts the same window over the streamed alerts (`AlertTable.related_counts`).
- `group_<name>`: 1.0 if the alert carries the rule group, else 0.0, one column per group of
  the training vocabulary. Unseen groups are ignored.

No ground truth is read here; training labels are joined in `triagebench.evaluation`.
"""

from __future__ import annotations

import math
import re
from array import array
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from triagebench.domain.alert import Alert
from triagebench.domain.errors import InvariantViolationError
from triagebench.domain.time import TimeWindow
from triagebench.ports.alerts import AlertSearch

FEATURE_SET_VERSION = "alert-features-v1"
OTHER_CODE = 0
BASE_FEATURES = ("rule_id", "host", "level", "hour_of_day", "related_alerts")
CATEGORICAL_FEATURES = ("rule_id", "host")
RELATED_INDEX = BASE_FEATURES.index("related_alerts")
DEFAULT_RELATED_WINDOW = timedelta(minutes=60)
_MICROSECOND = timedelta(microseconds=1)
_UNSAFE = re.compile(r"[^A-Za-z0-9_]")
_NO_LEVEL = -1
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def group_feature_name(group: str) -> str:
    """Column name of a rule group (LightGBM rejects JSON special characters in names)."""
    return "group_" + _UNSAFE.sub("_", group)


def related_window(moment: datetime, window: timedelta) -> TimeWindow:
    """The half-open window `[moment - window, moment)` whose alerts count as related."""
    return TimeWindow(moment - window, moment)


def count_related(search: AlertSearch, alert: Alert, window: timedelta) -> int:
    """Inference path: count related alerts of `alert` in the SIEM (see module docstring)."""
    result = search.search_alerts(
        alert.scenario_id, related_window(alert.timestamp, window), host=alert.host.name, limit=1
    )
    return result.total


def _sorted_unique(values: Sequence[str], what: str) -> tuple[str, ...]:
    if list(values) != sorted(set(values)):
        msg = f"{what} vocabulary must be sorted and unique"
        raise InvariantViolationError(msg)
    return tuple(values)


@dataclass(frozen=True, slots=True)
class FeatureSchema:
    """Vocabularies and window that turn an alert into a feature vector deterministically."""

    rule_ids: tuple[str, ...]
    hosts: tuple[str, ...]
    groups: tuple[str, ...]
    related_window: timedelta = DEFAULT_RELATED_WINDOW
    version: str = FEATURE_SET_VERSION
    _rule_codes: Mapping[str, int] = field(init=False, repr=False, compare=False)
    _host_codes: Mapping[str, int] = field(init=False, repr=False, compare=False)
    _group_columns: Mapping[str, int] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """Check vocabularies, window and version; build the code lookups."""
        _sorted_unique(self.rule_ids, "rule id")
        _sorted_unique(self.hosts, "host")
        _sorted_unique(self.groups, "group")
        if self.related_window <= timedelta(0):
            raise InvariantViolationError("the related window must be positive")
        if self.version != FEATURE_SET_VERSION:
            msg = f"unsupported feature set {self.version!r}; expected {FEATURE_SET_VERSION}"
            raise InvariantViolationError(msg)
        if len({group_feature_name(g) for g in self.groups}) != len(self.groups):
            raise InvariantViolationError("two rule groups map to the same column name")
        codes = {value: index for index, value in enumerate(self.rule_ids, start=1)}
        object.__setattr__(self, "_rule_codes", codes)
        hosts = {value: index for index, value in enumerate(self.hosts, start=1)}
        object.__setattr__(self, "_host_codes", hosts)
        columns = {g: len(BASE_FEATURES) + i for i, g in enumerate(self.groups)}
        object.__setattr__(self, "_group_columns", columns)

    @property
    def feature_names(self) -> tuple[str, ...]:
        """Column names in vector order."""
        return BASE_FEATURES + tuple(group_feature_name(g) for g in self.groups)

    @property
    def categorical_features(self) -> tuple[str, ...]:
        """Columns holding categorical codes."""
        return CATEGORICAL_FEATURES

    def encode_values(
        self,
        rule_id: str,
        host: str,
        groups: Iterable[str],
        level: int | None,
        hour: int,
        related: int,
    ) -> tuple[float, ...]:
        """Feature vector from raw values (used by both the training and inference paths)."""
        row = [0.0] * (len(BASE_FEATURES) + len(self.groups))
        row[0] = float(self._rule_codes.get(rule_id, OTHER_CODE))
        row[1] = float(self._host_codes.get(host, OTHER_CODE))
        row[2] = math.nan if level is None else float(level)
        row[3] = float(hour)
        row[RELATED_INDEX] = float(related)
        for group in groups:
            column = self._group_columns.get(group)
            if column is not None:
                row[column] = 1.0
        return tuple(row)

    def encode(self, alert: Alert, related: int) -> tuple[float, ...]:
        """Feature vector of `alert` given its related-alert count."""
        return self.encode_values(
            alert.rule_id,
            alert.host.name,
            alert.rule_groups,
            alert.severity_level,
            alert.timestamp.hour,
            related,
        )

    def to_dict(self) -> dict[str, object]:
        """JSON form stored in the model sidecar."""
        return {
            "version": self.version,
            "rule_ids": list(self.rule_ids),
            "hosts": list(self.hosts),
            "groups": list(self.groups),
            "related_window_seconds": int(self.related_window.total_seconds()),
            "feature_names": list(self.feature_names),
            "categorical_features": list(self.categorical_features),
            "other_code": OTHER_CODE,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> FeatureSchema:
        """Rebuild a schema from its sidecar form.

        Raises:
            InvariantViolationError: If the form is malformed or names other features.
        """
        try:
            schema = cls(
                rule_ids=_strings(data["rule_ids"]),
                hosts=_strings(data["hosts"]),
                groups=_strings(data["groups"]),
                related_window=timedelta(seconds=_integer(data["related_window_seconds"])),
                version=str(data["version"]),
            )
        except KeyError as exc:
            msg = f"feature schema lacks {exc.args[0]!r}"
            raise InvariantViolationError(msg) from exc
        if "feature_names" in data and _strings(data["feature_names"]) != schema.feature_names:
            raise InvariantViolationError("stored feature names differ from the schema's")
        return schema


def _strings(value: object) -> tuple[str, ...]:
    if not isinstance(value, list | tuple) or not all(isinstance(v, str) for v in value):
        raise InvariantViolationError("expected a list of strings")
    return tuple(str(v) for v in value)


def _integer(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvariantViolationError("expected an integer")
    return value


class _Interner[T: Hashable]:
    """Assigns provisional ids to values in first-seen order."""

    def __init__(self) -> None:
        self.ids: dict[T, int] = {}
        self.values: list[T] = []

    def __call__(self, value: T) -> int:
        found = self.ids.get(value)
        if found is None:
            found = len(self.values)
            self.ids[value] = found
            self.values.append(value)
        return found


@dataclass(frozen=True, slots=True)
class ScenarioRange:
    """Rows `[start, end)` of an `AlertTable` that belong to one scenario."""

    scenario: str
    start: int
    end: int


class AlertTable:
    """Training path: the label-free attributes of streamed alerts in compact arrays.

    Holds about 30 bytes per alert, so the three training scenarios (~1.17 M alerts) fit in
    a few tens of MB. Rows keep the order in which alerts were added.
    """

    def __init__(self) -> None:
        """Start empty."""
        self._rules: _Interner[str] = _Interner()
        self._hosts: _Interner[str] = _Interner()
        self._groupsets: _Interner[tuple[str, ...]] = _Interner()
        self._scenarios: _Interner[str] = _Interner()
        self._columns = {
            "scenario": array("i"),
            "rule": array("i"),
            "host": array("i"),
            "groupset": array("i"),
            "level": array("b"),
            "hour": array("b"),
        }
        self._micros = array("q")

    def __len__(self) -> int:
        """Number of rows."""
        return len(self._micros)

    def add(self, alert: Alert) -> None:
        """Append one alert (only its normalised, label-free fields are kept)."""
        columns = self._columns
        columns["scenario"].append(self._scenarios(alert.scenario_id))
        columns["rule"].append(self._rules(alert.rule_id))
        columns["host"].append(self._hosts(alert.host.name))
        columns["groupset"].append(self._groupsets(tuple(alert.rule_groups)))
        level = alert.severity_level
        columns["level"].append(_NO_LEVEL if level is None else level)
        columns["hour"].append(alert.timestamp.hour)
        self._micros.append(_to_micros(alert.timestamp))

    def scenario_ranges(self) -> tuple[ScenarioRange, ...]:
        """Contiguous row ranges per scenario, in insertion order."""
        ranges: list[ScenarioRange] = []
        codes = self._columns["scenario"]
        start = 0
        for index in range(1, len(codes) + 1):
            if index == len(codes) or codes[index] != codes[start]:
                name = self._scenarios.values[codes[start]]
                ranges.append(ScenarioRange(name, start, index))
                start = index
        return tuple(ranges)

    def schema(
        self, window: timedelta = DEFAULT_RELATED_WINDOW, min_count: int = 1
    ) -> FeatureSchema:
        """Build the feature schema from the vocabularies of this table's rows."""
        if min_count < 1:
            raise InvariantViolationError("min_count must be >= 1")
        rules = Counter(self._columns["rule"])
        hosts = Counter(self._columns["host"])
        groups: Counter[str] = Counter()
        for groupset, count in Counter(self._columns["groupset"]).items():
            for group in self._groupsets.values[groupset]:
                groups[group] += count
        return FeatureSchema(
            rule_ids=_frequent(rules, self._rules.values, min_count),
            hosts=_frequent(hosts, self._hosts.values, min_count),
            groups=tuple(sorted(g for g, n in groups.items() if n >= min_count)),
            related_window=window,
        )

    def related_counts(self, window: timedelta) -> array[int]:
        """Related-alert count of every row (same scenario and host, `[t - W, t)`)."""
        width = window // _MICROSECOND
        rows_by_key: defaultdict[tuple[int, int], list[int]] = defaultdict(list)
        scenarios, hosts = self._columns["scenario"], self._columns["host"]
        for index in range(len(self)):
            rows_by_key[(scenarios[index], hosts[index])].append(index)
        counts = array("q", bytes(8 * len(self)))
        micros = self._micros
        for rows in rows_by_key.values():
            times = sorted(micros[index] for index in rows)
            for index in rows:
                moment = micros[index]
                counts[index] = bisect_left(times, moment) - bisect_left(times, moment - width)
        return counts

    def matrix(self, schema: FeatureSchema, related: Sequence[int]) -> array[float]:
        """Row-major float32 feature matrix, each row built by `schema.encode_values`."""
        if len(related) != len(self):
            raise InvariantViolationError("one related count per row is required")
        values = array("f")
        cache: dict[tuple[int, int, int, int, int], tuple[float, ...]] = {}
        for index in range(len(self)):
            key = self._row_key(index)
            base = cache.get(key)
            if base is None:
                base = cache[key] = self._encode(schema, key)
            row = list(base)
            row[RELATED_INDEX] = float(related[index])
            values.extend(row)
        return values

    def _row_key(self, index: int) -> tuple[int, int, int, int, int]:
        columns = self._columns
        return (
            columns["rule"][index],
            columns["host"][index],
            columns["groupset"][index],
            columns["level"][index],
            columns["hour"][index],
        )

    def _encode(
        self, schema: FeatureSchema, key: tuple[int, int, int, int, int]
    ) -> tuple[float, ...]:
        rule, host, groupset, level, hour = key
        return schema.encode_values(
            self._rules.values[rule],
            self._hosts.values[host],
            self._groupsets.values[groupset],
            None if level == _NO_LEVEL else level,
            hour,
            0,
        )


def _frequent(counts: Counter[int], values: Sequence[str], min_count: int) -> tuple[str, ...]:
    return tuple(sorted(values[code] for code, n in counts.items() if n >= min_count))


def _to_micros(moment: datetime) -> int:
    """Whole microseconds since the epoch (exact integer arithmetic, no float rounding)."""
    return (moment - _EPOCH) // _MICROSECOND
