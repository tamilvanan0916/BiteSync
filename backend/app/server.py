"""Safe single-worker local server launcher (python -m app.server).

Validates settings via load_settings() (127.0.0.1 only, ports 1024-65535),
builds the FastAPI app via create_app(settings), and launches Uvicorn with
workers=1 and lifespan enabled. Never seeds the database automatically.
Importing this module starts no server and creates no files or directories.
"""

import argparse
import sys

from app.core.config import load_settings
from app.core.errors import ConfigError


def _build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog="python -m app.server",
        description="Start the BiteSync backend on 127.0.0.1 with one worker.",
        add_help=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    try:
        parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else 2

    try:
        settings = load_settings()
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception:
        print("Configuration validation failed.", file=sys.stderr)
        return 2

    try:
        import uvicorn

        from app.main import create_app

        app = create_app(settings)
        print(
            f"Starting BiteSync backend on http://{settings.host}:{settings.port} "
            "(workers=1).",
            flush=True,
        )
        uvicorn.run(
            app,
            host=settings.host,
            port=settings.port,
            workers=1,
            lifespan="on",
        )
    except KeyboardInterrupt:
        return 0
    except Exception:
        print("Server startup failed.", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
