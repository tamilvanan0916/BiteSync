"""Bind-address validation for the local BiteSync backend.

Only the exact IPv4 loopback address 127.0.0.1 is accepted. Hostnames,
other addresses, trimmed or case-folded variants, and non-string values
are all refused. No DNS lookups and no socket operations happen here.
"""

import re
from collections.abc import Mapping

LOOPBACK_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
MIN_PORT = 1024
MAX_PORT = 65535

HOST_REJECTED_MESSAGE = "BITESYNC_HOST must be exactly 127.0.0.1. Refusing to start."
PORT_REJECTED_MESSAGE = (
    "BITESYNC_PORT must be an integer from 1024 to 65535. Refusing to start."
)

# Digits only: no sign, no spaces, no underscores, no leading zeros.
_PORT_TEXT = re.compile(r"0|[1-9][0-9]{0,4}")


def validate_host(value: object) -> str:
    """Return the host if it is exactly 127.0.0.1, otherwise raise ValueError."""
    if type(value) is not str or value != LOOPBACK_HOST:
        raise ValueError(HOST_REJECTED_MESSAGE)
    return value


def validate_port(value: object) -> int:
    """Return the port if it is an int from 1024 to 65535. bool is refused."""
    if type(value) is not int or not MIN_PORT <= value <= MAX_PORT:
        raise ValueError(PORT_REJECTED_MESSAGE)
    return value


def load_bind_settings(environ: Mapping[str, str]) -> tuple[str, int]:
    """Read BITESYNC_HOST and BITESYNC_PORT from a mapping, with validation.

    Unset variables use the defaults. Set variables, including empty ones,
    must pass validation. A value is returned only when both are valid.
    """
    raw_host = environ.get("BITESYNC_HOST")
    host = LOOPBACK_HOST if raw_host is None else validate_host(raw_host)

    raw_port = environ.get("BITESYNC_PORT")
    if raw_port is None:
        return host, DEFAULT_PORT
    if _PORT_TEXT.fullmatch(raw_port) is None:
        raise ValueError(PORT_REJECTED_MESSAGE)
    return host, validate_port(int(raw_port))
