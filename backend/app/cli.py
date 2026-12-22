"""Backend CLI for config checks and explicit simulated catalog seeding.

--check-config validates configuration only and never imports Uvicorn, FastAPI,
or SQLAlchemy, never initializes SQLite, never creates directories, and never
opens sockets. --seed is strictly opt-in and imports database modules lazily.
"""

import argparse
import json
import sys

from app.core.config import load_settings
from app.core.errors import ConfigError, DatabaseBusyError


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="BiteSync backend CLI.",
        add_help=True,
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check-config",
        action="store_true",
        help="Validate configuration without starting a server or touching disk.",
    )
    mode.add_argument(
        "--seed",
        action="store_true",
        help="Explicitly initialize the DB schema and seed the simulated catalog.",
    )
    mode.add_argument(
        "--seed-demo",
        action="store_true",
        help="Seed the catalog and reproducible Smart Combo demo baskets.",
    )
    return parser


def _run_seed(*, demo: bool = False) -> int:
    from app.db.seed import seed_simulated_catalog
    from app.db.session import (
        SchemaVersionError,
        create_session_factory,
        create_sqlite_engine,
        init_db,
    )

    try:
        settings = load_settings()
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception:
        print("Configuration validation failed.", file=sys.stderr)
        return 2

    engine = None
    try:
        engine = create_sqlite_engine(settings.database_path)
        init_db(engine)
        session_factory = create_session_factory(engine)
        inserted = seed_simulated_catalog(session_factory)
        if demo:
            from app.db.combo_models import init_combo_db
            from app.services.synthetic_data_service import generate_synthetic_baskets

            init_combo_db(engine)
            stats = generate_synthetic_baskets(session_factory)
            inserted["synthetic_baskets"] = stats["inserted_baskets"]
    except SchemaVersionError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except DatabaseBusyError as exc:
        print(exc.message, file=sys.stderr)
        return 2
    except Exception:
        print("Simulated catalog seeding failed.", file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            engine.dispose()

    summary = json.dumps(
        {"data_source": "simulated", "inserted": inserted},
        sort_keys=True,
    )
    print(f"Simulated catalog seed completed. {summary}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else 2

    if args.seed or args.seed_demo:
        return _run_seed(demo=args.seed_demo)

    if not args.check_config:
        print("Usage: python -m app.cli (--check-config | --seed | --seed-demo)", file=sys.stderr)
        return 2

    try:
        settings = load_settings()
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception:
        print("Configuration validation failed.", file=sys.stderr)
        return 2

    summary = json.dumps(settings.safe_summary(), sort_keys=True)
    print(f"Configuration valid for {settings.host}:{settings.port}. {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
