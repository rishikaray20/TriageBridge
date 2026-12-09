"""`enrich_entity`: offline facts about a host name or IP address.

Only two sources, both offline: the address class from the standard library `ipaddress`,
and the documented asset role (`AssetDirectory`, from `config/assets.yaml`). Hosts that the
documentation does not describe are "undocumented"; a role never reveals ground truth.

Status (ADR 0022): a documented asset is a HIT. Any valid IP address is a HIT too, because
its class is computed deterministically; such a result is `derived` (a fact about the
argument, not retrieved evidence) unless the address is also a documented asset. Only an
undocumented host *name* is `empty_no_coverage`: nothing is known about it.
"""

from __future__ import annotations

import ipaddress

from pydantic import Field

from triagebench.application.tools.base import BaseTool, ToolArguments, echo_of
from triagebench.domain.investigation import InvestigationContext, ToolResult
from triagebench.domain.query import QueryStatus
from triagebench.domain.time import TimeWindow
from triagebench.ports.tools import AssetDirectory, AssetInfo

UNDOCUMENTED = "undocumented"


class EnrichEntityArguments(ToolArguments):
    """A host name or an IP address."""

    entity: str = Field(min_length=1, max_length=255, description="Host name or IP address.")


def address_class(text: str) -> str | None:
    """Describe an IP address (version and range type), or None if `text` is not an IP."""
    try:
        address = ipaddress.ip_address(text.strip())
    except ValueError:
        return None
    kinds = [
        label
        for label, flag in (
            ("loopback", address.is_loopback),
            ("link-local", address.is_link_local),
            ("multicast", address.is_multicast),
            ("reserved", address.is_reserved),
        )
        if flag
    ]
    scope = "private (non-global) range" if address.is_private else "public (global) range"
    extra = f", {', '.join(kinds)}" if kinds else ""
    return f"IPv{address.version} address {address} in a {scope}{extra}"


class EnrichEntityTool(BaseTool[EnrichEntityArguments]):
    """Address class and documented asset role of a host or IP (offline)."""

    name = "enrich_entity"
    description = (
        "Offline facts about a host name or IP address: whether the address is private or "
        "public, and the asset's documented role and network zone (e.g. web server, "
        "employee workstation). Hosts not in the asset documentation are 'undocumented'."
    )
    input_model = EnrichEntityArguments

    def __init__(self, assets: AssetDirectory, max_chars: int) -> None:
        """Wire the asset directory and the text budget."""
        super().__init__(max_chars)
        self._assets = assets

    def _execute(
        self, arguments: EnrichEntityArguments, context: InvestigationContext, window: TimeWindow
    ) -> ToolResult:
        entity = arguments.entity.strip()
        asset = self._assets.lookup(context.scenario_id, entity)
        address = address_class(entity)
        facts = [fact for fact in (address, _asset_text(asset)) if fact]
        if asset is None:
            facts.append(f"asset role: {UNDOCUMENTED} (not in the scenario's asset documentation)")
        known = asset is not None or address is not None
        return ToolResult(
            tool=self.name,
            status=QueryStatus.HIT if known else QueryStatus.EMPTY_NO_COVERAGE,
            text=f"enrich_entity {entity}: " + "; ".join(facts),
            row_count=1 if known else 0,
            query_echo=echo_of(arguments, window, entity=entity),
            window=window,
            host=asset.name if asset is not None else None,
            derived=asset is None and address is not None,
        )


def _asset_text(asset: AssetInfo | None) -> str | None:
    if asset is None:
        return None
    parts = [f"documented asset {asset.name}", f"role: {asset.role}"]
    if asset.zone:
        parts.append(f"zone: {asset.zone}")
    if asset.ip:
        parts.append(f"address: {asset.ip}")
    return ", ".join(parts)
