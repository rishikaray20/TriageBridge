"""structlog configuration: JSON lines on stderr, every event tagged with the run id."""

from __future__ import annotations

import logging
import sys
import uuid

import structlog

from triagebench.bootstrap.settings import LoggingSettings


def new_run_id() -> str:
    """Return a short random id that ties together all log lines of one command."""
    return uuid.uuid4().hex[:12]


def configure_logging(settings: LoggingSettings, run_id: str) -> None:
    """Configure structlog; components bind `component=...` on their own loggers."""
    renderer: structlog.typing.Processor = (
        structlog.processors.JSONRenderer()
        if settings.json_format
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping()[settings.level]
        ),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
        cache_logger_on_first_use=False,
    )
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(run_id=run_id)
