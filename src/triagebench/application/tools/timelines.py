"""`entity_timeline`, `logon_timeline` and `process_tree`.

Logon sources were verified on the russellmitchell index (docs/notes/field_mapping.md,
"Authentication-bearing sources"). `process_tree` is honest about a capability the data
lacks: the ECS allowlist has no parent-process field, so lineage cannot be rebuilt.
"""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from triagebench.application.tools.base import BaseTool, ToolArguments, echo_of
from triagebench.application.tools.common import (
    Rendering,
    TelemetryTool,
    choose_sources,
    no_data_result,
    query_to_tool_result,
)
from triagebench.application.tools.render import window_text
from triagebench.domain.investigation import InvestigationContext, ToolResult
from triagebench.domain.query import (
    MAX_QUERY_LIMIT,
    FieldFilter,
    QueryStatus,
    TelemetryQuerySpec,
)
from triagebench.domain.telemetry import EventDataset
from triagebench.domain.time import TimeWindow

# Sources that carry authentication events, and the filter that selects them (OR).
LOGON_SOURCES: tuple[EventDataset, ...] = (
    EventDataset.AUTH,
    EventDataset.OPENVPN,
    EventDataset.MAIL,
    EventDataset.AUDITD,
)
LOGON_EVENTS: tuple[FieldFilter, ...] = (
    FieldFilter("event.dataset", EventDataset.AUTH.value),  # sshd, PAM sessions, su
    FieldFilter("event.dataset", EventDataset.OPENVPN.value),  # VPN peers (user/ip)
    FieldFilter("event.action", "imap-login"),  # dovecot logins in mail.syslog
    FieldFilter("event.action", "user_auth"),  # auditd USER_AUTH
    FieldFilter("event.action", "user_login"),  # auditd USER_LOGIN
)

PROCESS_TREE_REASON = (
    "process lineage is not available in this telemetry: the normalised fields (ECS "
    "allowlist) have process.name, process.pid and process.executable but no parent "
    "process id, so a process tree cannot be built. Use search_events with process=<name> "
    "or text=<pid> to see what a process logged."
)


class TimelineArguments(ToolArguments):
    """A host or a user, optional sources, a row limit and the order."""

    host: str | None = Field(default=None, description="Host name (exact).")
    user: str | None = Field(default=None, description="User name (exact).")
    sources: list[EventDataset] | None = Field(
        default=None, min_length=1, description="Log sources; default: all with data."
    )
    limit: int | None = Field(default=None, ge=1, le=MAX_QUERY_LIMIT, description="Max rows.")
    newest_first: bool = Field(default=False, description="Show the latest events first.")

    @model_validator(mode="after")
    def _one_entity(self) -> Self:
        if (self.host is None) == (self.user is None):
            msg = "give exactly one of host or user"
            raise ValueError(msg)
        return self


class LogonArguments(ToolArguments):
    """A user and/or a host, a row limit and the order."""

    user: str | None = Field(default=None, description="User name (exact).")
    host: str | None = Field(default=None, description="Host name (exact).")
    limit: int | None = Field(default=None, ge=1, le=MAX_QUERY_LIMIT, description="Max rows.")
    newest_first: bool = Field(default=False, description="Show the latest events first.")

    @model_validator(mode="after")
    def _some_entity(self) -> Self:
        if self.host is None and self.user is None:
            msg = "give a user, a host or both"
            raise ValueError(msg)
        return self


class ProcessTreeArguments(ToolArguments):
    """A host and a process name or id."""

    host: str | None = Field(default=None, description="Host name (default: alert host).")
    process: str | None = Field(default=None, description="Process name.")
    pid: int | None = Field(default=None, ge=0, description="Process id.")


class EntityTimelineTool(TelemetryTool[TimelineArguments]):
    """Chronological activity of one host or one user."""

    name = "entity_timeline"
    description = (
        "Chronological activity of one host or one user across log sources in a time "
        "window, one line per event. Pass host=<host name> or user=<user name>; there is "
        "no 'entity' argument (for an IP address use search_events with ip=<address>). "
        "Empty results state whether coverage was complete."
    )
    input_model = TimelineArguments

    def _execute(
        self, arguments: TimelineArguments, context: InvestigationContext, window: TimeWindow
    ) -> ToolResult:
        rows = self._rows(arguments.limit)
        choice = choose_sources(self._coverage, context, window, arguments.host, arguments.sources)
        echo = echo_of(arguments, window, limit=rows, sources=[s.value for s in choice.sources])
        if not choice.sources and choice.report is not None:
            return no_data_result(self.name, choice.report, arguments.host, echo)
        users = (
            (
                FieldFilter("user.name", arguments.user),
                FieldFilter("user.target.name", arguments.user),
            )
            if arguments.user is not None
            else ()
        )
        spec = TelemetryQuerySpec(
            scenario_id=context.scenario_id,
            window=window,
            sources=choice.sources,
            any_of=users,
            host=arguments.host,
            limit=rows,
            newest_first=arguments.newest_first,
        )
        entity = f"host {arguments.host}" if arguments.host else f"user {arguments.user}"
        header = f"entity_timeline of {entity} in {window_text(window)}{choice.note}"
        rendering = Rendering(self.name, header, self._max_chars, echo)
        return query_to_tool_result(self._telemetry.search(spec), rendering)


class LogonTimelineTool(TelemetryTool[LogonArguments]):
    """Authentication events (SSH, PAM sessions, su, VPN, IMAP, auditd) for a user or host."""

    name = "logon_timeline"
    description = (
        "Authentication and session events (sshd, PAM sessions, su, OpenVPN, IMAP logins, "
        "auditd USER_AUTH/USER_LOGIN) for a user and/or a host in a time window, in time "
        "order. Arguments: user, host, start, end, limit (no text filter). Empty results "
        "state whether the logon sources had complete coverage."
    )
    input_model = LogonArguments

    def _execute(
        self, arguments: LogonArguments, context: InvestigationContext, window: TimeWindow
    ) -> ToolResult:
        rows = self._rows(arguments.limit)
        choice = choose_sources(
            self._coverage, context, window, arguments.host, None, LOGON_SOURCES
        )
        echo = echo_of(arguments, window, limit=rows, sources=[s.value for s in choice.sources])
        if not choice.sources and choice.report is not None:
            return no_data_result(self.name, choice.report, arguments.host, echo)
        users = (FieldFilter("user.name", arguments.user),) if arguments.user else ()
        spec = TelemetryQuerySpec(
            scenario_id=context.scenario_id,
            window=window,
            sources=choice.sources,
            filters=users,
            any_of=LOGON_EVENTS,
            host=arguments.host,
            limit=rows,
            newest_first=arguments.newest_first,
        )
        who = " ".join(
            part
            for part in (
                f"user {arguments.user}" if arguments.user else "",
                f"host {arguments.host}" if arguments.host else "",
            )
            if part
        )
        header = f"logon_timeline of {who} in {window_text(window)}{choice.note}"
        rendering = Rendering(self.name, header, self._max_chars, echo)
        return query_to_tool_result(self._telemetry.search(spec), rendering)


class ProcessTreeTool(BaseTool[ProcessTreeArguments]):
    """Reports honestly that process lineage is not in the data (UNSUPPORTED)."""

    name = "process_tree"
    description = (
        "Parent/child process lineage on a host. NOTE: this dataset has no parent-process "
        "field, so the tool reports UNSUPPORTED; use search_events with process=<name>."
    )
    input_model = ProcessTreeArguments

    def _execute(
        self, arguments: ProcessTreeArguments, context: InvestigationContext, window: TimeWindow
    ) -> ToolResult:
        host = arguments.host or context.alert.host.name
        return ToolResult(
            tool=self.name,
            status=QueryStatus.UNSUPPORTED,
            text=f"UNSUPPORTED: {PROCESS_TREE_REASON}",
            detail=PROCESS_TREE_REASON,
            query_echo=echo_of(arguments, window, host=host),
            window=window,
            host=host,
        )
