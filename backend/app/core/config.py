"""Controlled backend configuration powered by pydantic-settings and python-dotenv.

Precedence is strictly: process environment > resolved dotenv file > defaults.
Global os.environ is never mutated. BITESYNC_ENV_FILE is read exclusively
from the process environment and never recursively from a dotenv file.

No database file or parent directory is ever created during module import
or configuration loading.
"""

import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import Field, ValidationError, field_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from app.core.errors import ConfigError
from app.core.host_validation import (
    DEFAULT_PORT,
    HOST_REJECTED_MESSAGE,
    LOOPBACK_HOST,
    MAX_PORT,
    MIN_PORT,
    PORT_REJECTED_MESSAGE,
    _PORT_TEXT,
    validate_host,
    validate_port,
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_DIR.parent
DEFAULT_ENV_FILE = BACKEND_DIR / ".env"

DEFAULT_FRONTEND_ORIGIN = "http://127.0.0.1:5173"
DEFAULT_DATABASE_PATH = "./data/bitesync.db"
DEFAULT_MAX_GROUP_SIZE = 10
DEFAULT_SHARED_CHARGE_SIMULATED_PAISE = 3000
DEFAULT_SOLO_FEE_ASSUMED_PAISE = 3000
DEFAULT_DEMO_SESSION_TTL_SECONDS = 7200
DEFAULT_DEMO_SESSION_MAX_ACTIVE = 50
DEFAULT_RATE_LIMIT_HEALTH_PER_MIN = 60
DEFAULT_RATE_LIMIT_DEMO_SESSION_PER_MIN = 10
DEFAULT_SWIGGY_MCP_ENABLED = False
DEFAULT_SWIGGY_MCP_TIMEOUT_SECONDS = 8.0
DEFAULT_ALLOW_PUBLIC_DEPLOY = False
PUBLIC_BIND_HOST = "0.0.0.0"
MIN_PARTNER_API_KEY_LENGTH = 16

ENV_FILE_REJECTED_MESSAGE = (
    "BITESYNC_ENV_FILE must be unset, empty (to disable dotenv), "
    "or point to a readable UTF-8 file."
)
FRONTEND_ORIGIN_REJECTED_MESSAGE = (
    "BITESYNC_FRONTEND_ORIGIN must be http://127.0.0.1:<1024-65535>."
)
PUBLIC_FRONTEND_ORIGIN_REJECTED_MESSAGE = (
    "BITESYNC_FRONTEND_ORIGIN must be http://127.0.0.1:<1024-65535> or an "
    "exact https://<hostname> origin (no wildcard, path, or trailing slash)."
)
PUBLIC_HOST_REJECTED_MESSAGE = (
    "BITESYNC_HOST must be 127.0.0.1 or 0.0.0.0 when BITESYNC_ALLOW_PUBLIC_DEPLOY=true."
)
ALLOW_PUBLIC_DEPLOY_REJECTED_MESSAGE = (
    "BITESYNC_ALLOW_PUBLIC_DEPLOY must be a boolean (true/false/1/0)."
)
DATABASE_PATH_REJECTED_MESSAGE = (
    "BITESYNC_DATABASE_PATH must be an absolute file path or a relative file "
    "path within backend/ (not :memory:)."
)
TOKEN_DIR_REJECTED_MESSAGE = (
    "BITESYNC_SWIGGY_TOKEN_DIR must resolve outside the repository root."
)
MAX_GROUP_SIZE_REJECTED_MESSAGE = (
    "BITESYNC_MAX_GROUP_SIZE must be an integer from 1 to 10."
)
NON_NEGATIVE_PAISE_MESSAGE = "Value must be a non-negative integer in paise."
DEMO_SESSION_TTL_REJECTED_MESSAGE = (
    "BITESYNC_DEMO_SESSION_TTL_SECONDS must be an integer from 60 to 86400."
)
DEMO_SESSION_MAX_ACTIVE_REJECTED_MESSAGE = (
    "BITESYNC_DEMO_SESSION_MAX_ACTIVE must be an integer from 1 to 500."
)
RATE_LIMIT_REJECTED_MESSAGE = "Rate limit must be an integer >= 1."
PARTNER_API_KEY_REJECTED_MESSAGE = (
    "BITESYNC_PARTNER_API_KEY must be unset, empty, or at least 16 characters "
    "with no leading/trailing whitespace."
)
SWIGGY_MCP_ENABLED_REJECTED_MESSAGE = (
    "BITESYNC_SWIGGY_MCP_ENABLED must be a boolean (true/false/1/0)."
)
SWIGGY_MCP_URL_REJECTED_MESSAGE = (
    "BITESYNC_SWIGGY_MCP_URL must be an https://mcp.swiggy.com URL (default port or 443)."
)
SWIGGY_COORDINATE_REJECTED_MESSAGE = (
    "Swiggy campus coordinates must be finite numbers within valid latitude/longitude bounds."
)
SWIGGY_TIMEOUT_REJECTED_MESSAGE = (
    "BITESYNC_SWIGGY_MCP_TIMEOUT_SECONDS must be a number from 1 to 30."
)

EnvSource = Literal["default_env", "custom_env", "disabled", "absent"]

_FRONTEND_ORIGIN_PATTERN = re.compile(r"^http://127\.0\.0\.1:(0|[1-9][0-9]{0,4})$")
_PUBLIC_HOSTNAME_PATTERN = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)
_STRICT_UINT_PATTERN = re.compile(r"0|[1-9][0-9]*")

_FIELD_DEFAULT_MESSAGES: dict[str, str] = {
    "BITESYNC_HOST": HOST_REJECTED_MESSAGE,
    "BITESYNC_PORT": PORT_REJECTED_MESSAGE,
    "allow_public_deploy": ALLOW_PUBLIC_DEPLOY_REJECTED_MESSAGE,
    "BITESYNC_ALLOW_PUBLIC_DEPLOY": ALLOW_PUBLIC_DEPLOY_REJECTED_MESSAGE,
    "BITESYNC_FRONTEND_ORIGIN": FRONTEND_ORIGIN_REJECTED_MESSAGE,
    "BITESYNC_DATABASE_PATH": DATABASE_PATH_REJECTED_MESSAGE,
    "BITESYNC_SWIGGY_TOKEN_DIR": TOKEN_DIR_REJECTED_MESSAGE,
    "BITESYNC_MAX_GROUP_SIZE": MAX_GROUP_SIZE_REJECTED_MESSAGE,
    "BITESYNC_SHARED_CHARGE_SIMULATED_PAISE": NON_NEGATIVE_PAISE_MESSAGE,
    "BITESYNC_SOLO_FEE_ASSUMED_PAISE": NON_NEGATIVE_PAISE_MESSAGE,
    "BITESYNC_DEMO_SESSION_TTL_SECONDS": DEMO_SESSION_TTL_REJECTED_MESSAGE,
    "BITESYNC_DEMO_SESSION_MAX_ACTIVE": DEMO_SESSION_MAX_ACTIVE_REJECTED_MESSAGE,
    "BITESYNC_RATE_LIMIT_HEALTH_PER_MIN": RATE_LIMIT_REJECTED_MESSAGE,
    "BITESYNC_RATE_LIMIT_DEMO_SESSION_PER_MIN": RATE_LIMIT_REJECTED_MESSAGE,
    "BITESYNC_PARTNER_API_KEY": PARTNER_API_KEY_REJECTED_MESSAGE,
    "BITESYNC_SWIGGY_MCP_ENABLED": SWIGGY_MCP_ENABLED_REJECTED_MESSAGE,
    "BITESYNC_SWIGGY_MCP_URL": SWIGGY_MCP_URL_REJECTED_MESSAGE,
    "BITESYNC_SWIGGY_CAMPUS_LAT": SWIGGY_COORDINATE_REJECTED_MESSAGE,
    "BITESYNC_SWIGGY_CAMPUS_LNG": SWIGGY_COORDINATE_REJECTED_MESSAGE,
    "BITESYNC_SWIGGY_MCP_TIMEOUT_SECONDS": SWIGGY_TIMEOUT_REJECTED_MESSAGE,
}


def _parse_strict_int(
    value: object,
    *,
    min_value: int,
    max_value: int | None,
    message: str,
) -> int:
    if type(value) is int:
        parsed = value
    elif type(value) is str and _STRICT_UINT_PATTERN.fullmatch(value) is not None:
        parsed = int(value)
    else:
        raise ValueError(message)

    if parsed < min_value:
        raise ValueError(message)
    if max_value is not None and parsed > max_value:
        raise ValueError(message)
    return parsed


def validate_frontend_origin(value: object) -> str:
    """Accept only http://127.0.0.1:<1024-65535> with no path or extras."""
    if type(value) is not str:
        raise ValueError(FRONTEND_ORIGIN_REJECTED_MESSAGE)
    match = _FRONTEND_ORIGIN_PATTERN.fullmatch(value)
    if match is None:
        raise ValueError(FRONTEND_ORIGIN_REJECTED_MESSAGE)
    port = int(match.group(1))
    if not MIN_PORT <= port <= MAX_PORT:
        raise ValueError(FRONTEND_ORIGIN_REJECTED_MESSAGE)
    return value


def validate_public_frontend_origin(value: object) -> str:
    """Accept exact local loopback origin or exact lowercase https://<host> origin."""
    try:
        return validate_frontend_origin(value)
    except ValueError:
        pass
    if type(value) is not str or not value or value != value.strip() or "\x00" in value:
        raise ValueError(PUBLIC_FRONTEND_ORIGIN_REJECTED_MESSAGE)
    if "*" in value or value.endswith("/"):
        raise ValueError(PUBLIC_FRONTEND_ORIGIN_REJECTED_MESSAGE)
    parts = urlsplit(value)
    try:
        port = parts.port
    except ValueError:
        raise ValueError(PUBLIC_FRONTEND_ORIGIN_REJECTED_MESSAGE) from None
    hostname = parts.hostname or ""
    if (
        parts.scheme != "https"
        or parts.path
        or parts.query
        or parts.fragment
        or parts.username
        or parts.password
        or not _PUBLIC_HOSTNAME_PATTERN.fullmatch(hostname)
        or (port is not None and port != 443 and not MIN_PORT <= port <= MAX_PORT)
    ):
        raise ValueError(PUBLIC_FRONTEND_ORIGIN_REJECTED_MESSAGE)
    expected = f"https://{hostname}" + (f":{port}" if port is not None else "")
    if value != expected:
        raise ValueError(PUBLIC_FRONTEND_ORIGIN_REJECTED_MESSAGE)
    return value


def _parse_strict_bool(value: object, *, message: str) -> bool:
    if type(value) is bool:
        return value
    if type(value) is str:
        norm = value.strip().lower()
        if norm in ("true", "1", "yes"):
            return True
        if norm in ("false", "0", "no", ""):
            return False
    raise ValueError(message)


def validate_database_path(value: object, *, backend_dir: Path = BACKEND_DIR) -> Path:
    """Validate and resolve BITESYNC_DATABASE_PATH without creating any files or dirs."""
    if type(value) is not str:
        raise ValueError(DATABASE_PATH_REJECTED_MESSAGE)
    if not value or value != value.strip() or "\x00" in value:
        raise ValueError(DATABASE_PATH_REJECTED_MESSAGE)

    lowered = value.casefold()
    if lowered == ":memory:" or lowered.startswith("file:"):
        raise ValueError(DATABASE_PATH_REJECTED_MESSAGE)
    if value.endswith(("/", "\\")):
        raise ValueError(DATABASE_PATH_REJECTED_MESSAGE)

    raw_path = Path(value)
    if raw_path.is_absolute():
        resolved = raw_path.resolve()
    else:
        if raw_path.drive or raw_path.root:
            raise ValueError(DATABASE_PATH_REJECTED_MESSAGE)
        backend_resolved = backend_dir.resolve()
        resolved = (backend_resolved / raw_path).resolve()
        if not resolved.is_relative_to(backend_resolved) or resolved == backend_resolved:
            raise ValueError(DATABASE_PATH_REJECTED_MESSAGE)

    if not resolved.name:
        raise ValueError(DATABASE_PATH_REJECTED_MESSAGE)
    if resolved.exists() and resolved.is_dir():
        raise ValueError(DATABASE_PATH_REJECTED_MESSAGE)
    return resolved


def validate_swiggy_token_dir(
    value: object,
    *,
    backend_dir: Path = BACKEND_DIR,
    repo_root: Path = REPO_ROOT,
) -> Path | None:
    """Validate BITESYNC_SWIGGY_TOKEN_DIR without reading, listing, or creating it."""
    if value is None:
        return None
    if type(value) is not str:
        raise ValueError(TOKEN_DIR_REJECTED_MESSAGE)
    if value == "":
        return None
    if not value.strip() or value != value.strip() or "\x00" in value:
        raise ValueError(TOKEN_DIR_REJECTED_MESSAGE)

    raw_path = Path(value)
    if raw_path.is_absolute():
        resolved = raw_path.resolve()
    else:
        if raw_path.drive or raw_path.root:
            raise ValueError(TOKEN_DIR_REJECTED_MESSAGE)
        resolved = (backend_dir.resolve() / raw_path).resolve()

    if resolved.is_relative_to(repo_root.resolve()):
        raise ValueError(TOKEN_DIR_REJECTED_MESSAGE)
    return resolved


def _verify_readable_utf8_file(candidate: Path) -> None:
    if not os.path.lexists(candidate) or not candidate.is_file():
        raise ConfigError([("BITESYNC_ENV_FILE", ENV_FILE_REJECTED_MESSAGE)])
    try:
        candidate.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise ConfigError([("BITESYNC_ENV_FILE", ENV_FILE_REJECTED_MESSAGE)]) from None


def resolve_env_file(
    environ: Mapping[str, str] | None = None,
    *,
    backend_dir: Path = BACKEND_DIR,
) -> tuple[Path | None, EnvSource]:
    """Resolve the dotenv path strictly from the process environment."""
    source = os.environ if environ is None else environ
    if "BITESYNC_ENV_FILE" not in source:
        default_path = (backend_dir / ".env").resolve()
        if not os.path.lexists(default_path):
            return None, "absent"
        _verify_readable_utf8_file(default_path)
        return default_path, "default_env"

    raw = source["BITESYNC_ENV_FILE"]
    if type(raw) is not str:
        raise ConfigError([("BITESYNC_ENV_FILE", ENV_FILE_REJECTED_MESSAGE)])
    if raw == "":
        return None, "disabled"
    if not raw.strip() or raw != raw.strip() or "\x00" in raw:
        raise ConfigError([("BITESYNC_ENV_FILE", ENV_FILE_REJECTED_MESSAGE)])

    raw_path = Path(raw)
    if raw_path.is_absolute():
        candidate = raw_path.resolve()
    else:
        if raw_path.drive or raw_path.root:
            raise ConfigError([("BITESYNC_ENV_FILE", ENV_FILE_REJECTED_MESSAGE)])
        candidate = (backend_dir.resolve() / raw_path).resolve()

    _verify_readable_utf8_file(candidate)
    return candidate, "custom_env"


class _RawSettings(BaseSettings):
    """Internal settings model enforcing env > dotenv > defaults."""

    model_config = SettingsConfigDict(
        env_file=None,
        env_file_encoding="utf-8",
        env_ignore_empty=False,
        case_sensitive=True,
        extra="ignore",
        frozen=True,
    )

    allow_public_deploy: bool = Field(
        default=DEFAULT_ALLOW_PUBLIC_DEPLOY,
        validation_alias="BITESYNC_ALLOW_PUBLIC_DEPLOY",
    )
    host: str = Field(default=LOOPBACK_HOST, validation_alias="BITESYNC_HOST")
    port: int = Field(default=DEFAULT_PORT, validation_alias="BITESYNC_PORT")
    frontend_origin: str = Field(
        default=DEFAULT_FRONTEND_ORIGIN,
        validation_alias="BITESYNC_FRONTEND_ORIGIN",
    )
    database_path: str = Field(
        default=DEFAULT_DATABASE_PATH,
        validation_alias="BITESYNC_DATABASE_PATH",
    )
    swiggy_token_dir: str | None = Field(
        default=None,
        validation_alias="BITESYNC_SWIGGY_TOKEN_DIR",
    )
    max_group_size: int = Field(
        default=DEFAULT_MAX_GROUP_SIZE,
        validation_alias="BITESYNC_MAX_GROUP_SIZE",
    )
    shared_charge_simulated_paise: int = Field(
        default=DEFAULT_SHARED_CHARGE_SIMULATED_PAISE,
        validation_alias="BITESYNC_SHARED_CHARGE_SIMULATED_PAISE",
    )
    solo_fee_assumed_paise: int = Field(
        default=DEFAULT_SOLO_FEE_ASSUMED_PAISE,
        validation_alias="BITESYNC_SOLO_FEE_ASSUMED_PAISE",
    )
    demo_session_ttl_seconds: int = Field(
        default=DEFAULT_DEMO_SESSION_TTL_SECONDS,
        validation_alias="BITESYNC_DEMO_SESSION_TTL_SECONDS",
    )
    demo_session_max_active: int = Field(
        default=DEFAULT_DEMO_SESSION_MAX_ACTIVE,
        validation_alias="BITESYNC_DEMO_SESSION_MAX_ACTIVE",
    )
    rate_limit_health_per_min: int = Field(
        default=DEFAULT_RATE_LIMIT_HEALTH_PER_MIN,
        validation_alias="BITESYNC_RATE_LIMIT_HEALTH_PER_MIN",
    )
    rate_limit_demo_session_per_min: int = Field(
        default=DEFAULT_RATE_LIMIT_DEMO_SESSION_PER_MIN,
        validation_alias="BITESYNC_RATE_LIMIT_DEMO_SESSION_PER_MIN",
    )
    partner_api_key: str | None = Field(
        default=None,
        validation_alias="BITESYNC_PARTNER_API_KEY",
    )
    swiggy_mcp_enabled: bool = Field(
        default=DEFAULT_SWIGGY_MCP_ENABLED,
        validation_alias="BITESYNC_SWIGGY_MCP_ENABLED",
    )
    swiggy_mcp_url: str | None = Field(
        default=None,
        validation_alias="BITESYNC_SWIGGY_MCP_URL",
    )
    swiggy_campus_lat: float | None = Field(
        default=None,
        validation_alias="BITESYNC_SWIGGY_CAMPUS_LAT",
    )
    swiggy_campus_lng: float | None = Field(
        default=None,
        validation_alias="BITESYNC_SWIGGY_CAMPUS_LNG",
    )
    swiggy_mcp_timeout_seconds: float = Field(
        default=DEFAULT_SWIGGY_MCP_TIMEOUT_SECONDS,
        validation_alias="BITESYNC_SWIGGY_MCP_TIMEOUT_SECONDS",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        del settings_cls, init_settings, file_secret_settings
        return (env_settings, dotenv_settings)

    @field_validator("allow_public_deploy", mode="before")
    @classmethod
    def _check_allow_public_deploy(cls, value: Any) -> bool:
        return _parse_strict_bool(value, message=ALLOW_PUBLIC_DEPLOY_REJECTED_MESSAGE)

    @field_validator("host", mode="before")
    @classmethod
    def _check_host(cls, value: Any) -> str:
        if type(value) is not str:
            raise ValueError(HOST_REJECTED_MESSAGE)
        return value

    @field_validator("port", mode="before")
    @classmethod
    def _check_port(cls, value: Any) -> int:
        if type(value) is int:
            return validate_port(value)
        if type(value) is str and _PORT_TEXT.fullmatch(value) is not None:
            return validate_port(int(value))
        raise ValueError(PORT_REJECTED_MESSAGE)

    @field_validator("frontend_origin", mode="before")
    @classmethod
    def _check_frontend_origin(cls, value: Any) -> str:
        if type(value) is not str:
            raise ValueError(FRONTEND_ORIGIN_REJECTED_MESSAGE)
        return value

    @field_validator("max_group_size", mode="before")
    @classmethod
    def _check_max_group_size(cls, value: Any) -> int:
        return _parse_strict_int(
            value,
            min_value=1,
            max_value=DEFAULT_MAX_GROUP_SIZE,
            message=MAX_GROUP_SIZE_REJECTED_MESSAGE,
        )

    @field_validator(
        "shared_charge_simulated_paise",
        "solo_fee_assumed_paise",
        mode="before",
    )
    @classmethod
    def _check_non_negative_paise(cls, value: Any) -> int:
        return _parse_strict_int(
            value,
            min_value=0,
            max_value=None,
            message=NON_NEGATIVE_PAISE_MESSAGE,
        )

    @field_validator("demo_session_ttl_seconds", mode="before")
    @classmethod
    def _check_demo_session_ttl(cls, value: Any) -> int:
        return _parse_strict_int(
            value,
            min_value=60,
            max_value=86400,
            message=DEMO_SESSION_TTL_REJECTED_MESSAGE,
        )

    @field_validator("demo_session_max_active", mode="before")
    @classmethod
    def _check_demo_session_max_active(cls, value: Any) -> int:
        return _parse_strict_int(
            value,
            min_value=1,
            max_value=500,
            message=DEMO_SESSION_MAX_ACTIVE_REJECTED_MESSAGE,
        )

    @field_validator(
        "rate_limit_health_per_min",
        "rate_limit_demo_session_per_min",
        mode="before",
    )
    @classmethod
    def _check_rate_limit(cls, value: Any) -> int:
        return _parse_strict_int(
            value,
            min_value=1,
            max_value=None,
            message=RATE_LIMIT_REJECTED_MESSAGE,
        )

    @field_validator("partner_api_key", mode="before")
    @classmethod
    def _check_partner_api_key(cls, value: Any) -> str | None:
        if value is None or value == "":
            return None
        if type(value) is not str:
            raise ValueError(PARTNER_API_KEY_REJECTED_MESSAGE)
        if value != value.strip() or "\x00" in value or len(value) < MIN_PARTNER_API_KEY_LENGTH:
            raise ValueError(PARTNER_API_KEY_REJECTED_MESSAGE)
        return value

    @field_validator("swiggy_mcp_enabled", mode="before")
    @classmethod
    def _check_swiggy_mcp_enabled(cls, value: Any) -> bool:
        return _parse_strict_bool(value, message=SWIGGY_MCP_ENABLED_REJECTED_MESSAGE)

    @field_validator("swiggy_mcp_url", mode="before")
    @classmethod
    def _check_swiggy_mcp_url(cls, value: Any) -> str | None:
        if value is None or value == "":
            return None
        if type(value) is not str or value != value.strip() or "\x00" in value:
            raise ValueError(SWIGGY_MCP_URL_REJECTED_MESSAGE)
        parts = urlsplit(value)
        try:
            port = parts.port
        except ValueError:
            raise ValueError(SWIGGY_MCP_URL_REJECTED_MESSAGE) from None
        if (
            parts.scheme != "https"
            or parts.hostname != "mcp.swiggy.com"
            or port not in (None, 443)
            or parts.username
            or parts.password
        ):
            raise ValueError(SWIGGY_MCP_URL_REJECTED_MESSAGE)
        return value

    @field_validator("swiggy_campus_lat", mode="before")
    @classmethod
    def _check_swiggy_lat(cls, value: Any) -> float | None:
        if value is None or value == "":
            return None
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            raise ValueError(SWIGGY_COORDINATE_REJECTED_MESSAGE) from None
        if not math.isfinite(parsed) or not -90.0 <= parsed <= 90.0:
            raise ValueError(SWIGGY_COORDINATE_REJECTED_MESSAGE)
        return parsed

    @field_validator("swiggy_campus_lng", mode="before")
    @classmethod
    def _check_swiggy_lng(cls, value: Any) -> float | None:
        if value is None or value == "":
            return None
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            raise ValueError(SWIGGY_COORDINATE_REJECTED_MESSAGE) from None
        if not math.isfinite(parsed) or not -180.0 <= parsed <= 180.0:
            raise ValueError(SWIGGY_COORDINATE_REJECTED_MESSAGE)
        return parsed

    @field_validator("swiggy_mcp_timeout_seconds", mode="before")
    @classmethod
    def _check_swiggy_timeout(cls, value: Any) -> float:
        if type(value) is bool:
            raise ValueError(SWIGGY_TIMEOUT_REJECTED_MESSAGE)
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            raise ValueError(SWIGGY_TIMEOUT_REJECTED_MESSAGE) from None
        if not math.isfinite(parsed) or not 1.0 <= parsed <= 30.0:
            raise ValueError(SWIGGY_TIMEOUT_REJECTED_MESSAGE)
        return parsed


@dataclass(frozen=True, repr=False)
class Settings:
    """Immutable validated BiteSync backend settings with redacted repr."""

    host: str
    port: int
    frontend_origin: str
    database_path: Path
    swiggy_token_dir: Path | None
    max_group_size: int
    shared_charge_simulated_paise: int
    solo_fee_assumed_paise: int
    demo_session_ttl_seconds: int
    demo_session_max_active: int
    rate_limit_health_per_min: int
    rate_limit_demo_session_per_min: int
    env_source: EnvSource
    database_is_relative_to_backend: bool
    partner_api_key: str | None = None
    swiggy_mcp_enabled: bool = DEFAULT_SWIGGY_MCP_ENABLED
    swiggy_mcp_url: str | None = None
    swiggy_campus_lat: float | None = None
    swiggy_campus_lng: float | None = None
    swiggy_mcp_timeout_seconds: float = DEFAULT_SWIGGY_MCP_TIMEOUT_SECONDS
    allow_public_deploy: bool = DEFAULT_ALLOW_PUBLIC_DEPLOY

    def safe_summary(self) -> dict[str, object]:
        """Return non-secret configuration fields without paths or env values."""
        return {
            "host": self.host,
            "port": self.port,
            "frontend_origin": self.frontend_origin,
            "env_source": self.env_source,
            "database_configured": True,
            "database_is_relative_to_backend": self.database_is_relative_to_backend,
            "swiggy_token_dir_configured": self.swiggy_token_dir is not None,
            "max_group_size": self.max_group_size,
            "shared_charge_simulated_paise": self.shared_charge_simulated_paise,
            "solo_fee_assumed_paise": self.solo_fee_assumed_paise,
            "demo_session_ttl_seconds": self.demo_session_ttl_seconds,
            "demo_session_max_active": self.demo_session_max_active,
            "rate_limit_health_per_min": self.rate_limit_health_per_min,
            "rate_limit_demo_session_per_min": self.rate_limit_demo_session_per_min,
            "single_worker_only": True,
        }

    def __repr__(self) -> str:
        return (
            "Settings("
            f"host={self.host!r}, "
            f"port={self.port!r}, "
            f"frontend_origin={self.frontend_origin!r}, "
            f"env_source={self.env_source!r}, "
            f"database_configured=True, "
            f"swiggy_token_dir_configured={self.swiggy_token_dir is not None!r}"
            ")"
        )

    __str__ = __repr__


def load_settings(
    *,
    backend_dir: Path = BACKEND_DIR,
    repo_root: Path = REPO_ROOT,
) -> Settings:
    """Load and validate Settings without mutating os.environ or creating files."""
    env_file, env_source = resolve_env_file(os.environ, backend_dir=backend_dir)

    try:
        raw = _RawSettings(_env_file=env_file)
    except ValidationError as exc:
        issues: list[tuple[str, str]] = []
        seen_fields: set[str] = set()
        for err in exc.errors(include_input=False, include_url=False):
            loc = err.get("loc", ())
            field_name = str(loc[0]) if loc else "configuration"
            fixed_message = _FIELD_DEFAULT_MESSAGES.get(
                field_name,
                "Invalid configuration value.",
            )
            issues.append((field_name, fixed_message))
            seen_fields.add(field_name)

        allow_raw = os.environ.get("BITESYNC_ALLOW_PUBLIC_DEPLOY", "")
        try:
            public_mode = _parse_strict_bool(
                allow_raw, message=ALLOW_PUBLIC_DEPLOY_REJECTED_MESSAGE
            )
        except ValueError:
            public_mode = False
        if not public_mode:
            if "host" not in seen_fields and "BITESYNC_HOST" in os.environ:
                try:
                    validate_host(os.environ["BITESYNC_HOST"])
                except ValueError:
                    issues.insert(0, ("BITESYNC_HOST", HOST_REJECTED_MESSAGE))
            if (
                "frontend_origin" not in seen_fields
                and "BITESYNC_FRONTEND_ORIGIN" in os.environ
            ):
                try:
                    validate_frontend_origin(os.environ["BITESYNC_FRONTEND_ORIGIN"])
                except ValueError:
                    issues.append(("BITESYNC_FRONTEND_ORIGIN", FRONTEND_ORIGIN_REJECTED_MESSAGE))
        raise ConfigError(issues) from None

    path_issues: list[tuple[str, str]] = []
    if raw.allow_public_deploy:
        if raw.host not in (LOOPBACK_HOST, PUBLIC_BIND_HOST):
            path_issues.append(("BITESYNC_HOST", PUBLIC_HOST_REJECTED_MESSAGE))
        try:
            validate_public_frontend_origin(raw.frontend_origin)
        except ValueError:
            path_issues.append(
                ("BITESYNC_FRONTEND_ORIGIN", PUBLIC_FRONTEND_ORIGIN_REJECTED_MESSAGE)
            )
    else:
        try:
            validate_host(raw.host)
        except ValueError:
            path_issues.append(("BITESYNC_HOST", HOST_REJECTED_MESSAGE))
        try:
            validate_frontend_origin(raw.frontend_origin)
        except ValueError:
            path_issues.append(("BITESYNC_FRONTEND_ORIGIN", FRONTEND_ORIGIN_REJECTED_MESSAGE))

    database_path: Path | None = None
    swiggy_token_dir: Path | None = None

    try:
        database_path = validate_database_path(
            raw.database_path,
            backend_dir=backend_dir,
        )
    except ValueError:
        path_issues.append(("BITESYNC_DATABASE_PATH", DATABASE_PATH_REJECTED_MESSAGE))

    try:
        swiggy_token_dir = validate_swiggy_token_dir(
            raw.swiggy_token_dir,
            backend_dir=backend_dir,
            repo_root=repo_root,
        )
    except ValueError:
        path_issues.append(("BITESYNC_SWIGGY_TOKEN_DIR", TOKEN_DIR_REJECTED_MESSAGE))

    if path_issues or database_path is None:
        raise ConfigError(path_issues)

    is_relative = database_path.is_relative_to(backend_dir.resolve())
    return Settings(
        host=raw.host,
        port=raw.port,
        frontend_origin=raw.frontend_origin,
        database_path=database_path,
        swiggy_token_dir=swiggy_token_dir,
        max_group_size=raw.max_group_size,
        shared_charge_simulated_paise=raw.shared_charge_simulated_paise,
        solo_fee_assumed_paise=raw.solo_fee_assumed_paise,
        demo_session_ttl_seconds=raw.demo_session_ttl_seconds,
        demo_session_max_active=raw.demo_session_max_active,
        rate_limit_health_per_min=raw.rate_limit_health_per_min,
        rate_limit_demo_session_per_min=raw.rate_limit_demo_session_per_min,
        env_source=env_source,
        database_is_relative_to_backend=is_relative,
        partner_api_key=raw.partner_api_key,
        swiggy_mcp_enabled=raw.swiggy_mcp_enabled,
        swiggy_mcp_url=raw.swiggy_mcp_url,
        swiggy_campus_lat=raw.swiggy_campus_lat,
        swiggy_campus_lng=raw.swiggy_campus_lng,
        swiggy_mcp_timeout_seconds=raw.swiggy_mcp_timeout_seconds,
        allow_public_deploy=raw.allow_public_deploy,
    )
