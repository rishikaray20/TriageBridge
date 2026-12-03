"""Jinja2 `PromptRenderer` over the versioned templates in `prompts/`.

Templates are files named `<group>/<name>.v<N>.j2`; a template is requested as
`<group>/<name>` (latest version) or `<group>/<name>@v<N>` (pinned). The rendered prompt
carries `<group>/<name>@v<N>`, which goes into every ledger entry. Rendering is plain text
(no autoescaping), strict (undefined variables raise) and deterministic.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, TemplateError

from triagebench.domain.errors import ConfigurationError
from triagebench.ports.prompts import RenderedPrompt

_FILE = re.compile(r"^(?P<name>[a-z0-9_]+(?:/[a-z0-9_]+)*)\.v(?P<version>[1-9][0-9]*)\.j2$")


def _index(root: Path) -> dict[str, dict[int, str]]:
    index: dict[str, dict[int, str]] = {}
    for path in sorted(root.rglob("*.j2")):
        relative = path.relative_to(root).as_posix()
        match = _FILE.match(relative)
        if match is None:
            msg = f"prompt template {relative!r} does not follow <group>/<name>.v<N>.j2"
            raise ConfigurationError(msg)
        index.setdefault(match["name"], {})[int(match["version"])] = relative
    return index


class JinjaPromptRenderer:
    """Renders versioned prompt templates from a directory."""

    def __init__(self, prompts_dir: Path) -> None:
        """Index every template under `prompts_dir`.

        Raises:
            ConfigurationError: If the directory is missing or a file name is malformed.
        """
        if not prompts_dir.is_dir():
            msg = f"prompts directory not found: {prompts_dir}"
            raise ConfigurationError(msg)
        self._index = _index(prompts_dir)
        self._env = Environment(
            loader=FileSystemLoader(prompts_dir),
            undefined=StrictUndefined,
            autoescape=False,  # noqa: S701 - plain-text prompts for a model, never HTML
            trim_blocks=True,
            lstrip_blocks=True,
            keep_trailing_newline=False,
        )

    def templates(self) -> tuple[str, ...]:
        """Every available `name@vN`, sorted."""
        return tuple(
            f"{name}@v{version}"
            for name, versions in sorted(self._index.items())
            for version in sorted(versions)
        )

    def path_of(self, template: str) -> str:
        """The file (relative to the prompts directory) that `template` resolves to."""
        name, version = self._resolve(template)
        return self._index[name][version]

    def render(self, template: str, variables: Mapping[str, object]) -> RenderedPrompt:
        """Render `template` (`name` for the latest version or `name@vN`).

        Raises:
            ConfigurationError: If the template is unknown, invalid or a variable is missing.
        """
        name, version = self._resolve(template)
        try:
            text = self._env.get_template(self._index[name][version]).render(**variables)
        except TemplateError as exc:
            msg = f"cannot render prompt {name}@v{version}: {exc}"
            raise ConfigurationError(msg) from exc
        return RenderedPrompt(text=text.strip(), template=name, version=f"v{version}")

    def _resolve(self, template: str) -> tuple[str, int]:
        name, _, pinned = template.partition("@")
        versions = self._index.get(name)
        if not versions:
            msg = f"unknown prompt template {name!r}; available: {sorted(self._index)}"
            raise ConfigurationError(msg)
        if not pinned:
            return name, max(versions)
        number = int(pinned.removeprefix("v")) if pinned.removeprefix("v").isdigit() else -1
        if number not in versions:
            msg = f"prompt {name!r} has no version {pinned!r}; available: {sorted(versions)}"
            raise ConfigurationError(msg)
        return name, number
