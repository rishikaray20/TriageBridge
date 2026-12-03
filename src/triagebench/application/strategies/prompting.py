"""Rendering helper that records which template versions a triage used."""

from __future__ import annotations

from collections.abc import Mapping

from triagebench.application.strategies.session import TriageSession
from triagebench.ports.prompts import PromptRenderer


def render(
    session: TriageSession,
    renderer: PromptRenderer,
    template: str,
    variables: Mapping[str, object],
) -> str:
    """Render `template` and note its `name@version` in the session (DECISION entry)."""
    rendered = renderer.render(template, variables)
    session.templates.add(rendered.template_version)
    return rendered.text
