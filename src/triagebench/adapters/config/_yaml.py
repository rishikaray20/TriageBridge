"""Reading a YAML file into a JSON-like object, with library errors translated."""

from __future__ import annotations

from pathlib import Path

import yaml

from triagebench.domain.errors import ConfigurationError, NotFoundError


def read_yaml(path: Path) -> object:
    """Parse `path` with the safe loader.

    Raises:
        NotFoundError: If the file does not exist.
        ConfigurationError: If it is not valid YAML.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        msg = f"configuration file not found: {path}"
        raise NotFoundError(msg) from exc
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        msg = f"invalid YAML in {path}: {exc}"
        raise ConfigurationError(msg) from exc
