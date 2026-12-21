"""Safe standard-library logging helpers for the BiteSync backend.

Default level is WARNING. Only explicitly allowlisted non-sensitive fields
may be emitted; secrets, environment values, tokens, request bodies, and
sensitive paths are never logged.
"""

import logging

LOGGER_NAME = "bitesync"
DEFAULT_LOG_LEVEL = logging.WARNING

ALLOWED_LOG_FIELDS = frozenset(
    {
        "active_sessions",
        "component",
        "db_ready",
        "env_source",
        "error_code",
        "host",
        "port",
        "retry_after_seconds",
        "status",
        "status_code",
    }
)


def get_logger(name: str = LOGGER_NAME) -> logging.Logger:
    """Return a logger scoped under the BiteSync namespace."""
    if name == LOGGER_NAME or name.startswith(f"{LOGGER_NAME}."):
        return logging.getLogger(name)
    return logging.getLogger(f"{LOGGER_NAME}.{name}")


def configure_logging(level: int = DEFAULT_LOG_LEVEL) -> logging.Logger:
    """Configure standard-library logging once with a safe formatter."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    logger.propagate = False
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setLevel(level)
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
        )
        logger.addHandler(handler)
    return logger


def log_event(
    logger: logging.Logger,
    level: int,
    event: str,
    **fields: object,
) -> None:
    """Log a fixed event name with allowlisted scalar fields only."""
    parts = [f"event={event}"]
    for key in sorted(fields):
        if key not in ALLOWED_LOG_FIELDS:
            continue
        value = fields[key]
        if type(value) in (bool, int, str):
            parts.append(f"{key}={value}")
    logger.log(level, " ".join(parts))
