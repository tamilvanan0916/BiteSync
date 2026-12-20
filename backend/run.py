"""BiteSync backend launcher.

Phase 3: validates the bind configuration only. The FastAPI application
does not exist yet, so this script never starts a server.
"""

import os
import sys
from collections.abc import Mapping

from app.core.host_validation import load_bind_settings


def main(environ: Mapping[str, str] | None = None) -> int:
    source = os.environ if environ is None else environ
    try:
        host, port = load_bind_settings(source)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(
        f"Configuration valid for {host}:{port}. "
        "Server not started: application is not implemented until Phase 4."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
