"""Linux audit daemon records: `type=X msg=audit(EPOCH:SERIAL): key=value ...`."""

from __future__ import annotations

import re

from triagebench.adapters.parsers.common import put, put_ip, to_int
from triagebench.domain.telemetry import EventDataset, FieldValue
from triagebench.domain.time import from_epoch
from triagebench.ports.telemetry import ParseContext, ParsedLine

_RECORD = re.compile(
    r"^type=(?P<type>\S+) msg=audit\((?P<epoch>\d+(?:\.\d+)?):\d+\): ?(?P<rest>.*)$"
)
_PAIR = re.compile(r"(?<![\w-])(?P<key>[\w-]+)=(?P<value>\"[^\"]*\"|\S+)")
# USER_* records nest their payload in msg='...'; unwrap it so its pairs are visible.
_NESTED_MSG = re.compile(r"\bmsg='(?P<inner>[^']*)'?")
_UNSET_IDS = {"4294967295", "-1", "unset"}
_OUTCOMES = {"success": "success", "yes": "success", "1": "success"}


def _pairs(text: str) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for match in _PAIR.finditer(_NESTED_MSG.sub(r"\g<inner>", text)):
        key = match["key"]
        if key not in pairs:
            pairs[key] = match["value"].strip('"')
    return pairs


class AuditdParser:
    """Maps the security-relevant audit keys onto ECS fields."""

    @property
    def dataset(self) -> EventDataset:
        """The `event.dataset` this parser produces."""
        return EventDataset.AUDITD

    def parse(self, line: str, context: ParseContext) -> ParsedLine | None:  # noqa: ARG002
        """Parse one audit record; None if the header does not match."""
        match = _RECORD.match(line)
        if match is None:
            return None
        pairs = _pairs(match["rest"])
        fields: dict[str, FieldValue] = {"event.action": match["type"].lower()}
        put(fields, "process.pid", to_int(pairs.get("pid")))
        put(fields, "process.executable", pairs.get("exe"))
        put(fields, "process.name", pairs.get("comm"))
        uid = pairs.get("uid")
        put(fields, "user.id", None if uid in _UNSET_IDS else uid)
        put(fields, "user.name", pairs.get("acct"))
        put_ip(fields, "source.ip", pairs.get("addr"))
        result = pairs.get("res") or pairs.get("success")
        if result is not None:
            fields["event.outcome"] = _OUTCOMES.get(result, "failure")
        timestamp = from_epoch(float(match["epoch"]))
        return ParsedLine(timestamp=timestamp, message=match["rest"], fields=fields)
