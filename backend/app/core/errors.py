"""Domain errors and sanitized FastAPI exception handlers."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.core.logging import get_logger, log_event

if TYPE_CHECKING:
    from fastapi import FastAPI

logger = get_logger("errors")


class ConfigError(ValueError):
    """Configuration validation failure with redacted field issues only."""

    def __init__(self, issues: list[tuple[str, str]] | tuple[tuple[str, str], ...]):
        self.issues: tuple[tuple[str, str], ...] = tuple(issues)
        summary = "; ".join(f"{field}: {message}" for field, message in self.issues)
        super().__init__(summary or "Configuration validation failed.")


class AppError(Exception):
    """Base HTTP-facing domain error with a fixed safe message."""

    status_code: int = 500
    code: str = "INTERNAL_ERROR"
    message: str = "An unexpected error occurred."

    def __init__(
        self,
        message: str | None = None,
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = self.__class__.message if message is None else message
        self.headers = headers
        super().__init__(self.message)


class UnauthorizedError(AppError):
    status_code = 401
    code = "UNAUTHORIZED"
    message = "Authentication required."


class DemoSessionExpiredError(AppError):
    status_code = 401
    code = "DEMO_SESSION_EXPIRED"
    message = "Demo session has expired."


class ForbiddenError(AppError):
    status_code = 403
    code = "FORBIDDEN"
    message = "Access denied."


class NotFoundError(AppError):
    status_code = 404
    code = "NOT_FOUND"
    message = "Resource not found."


class ValidationFailedError(AppError):
    status_code = 422
    code = "VALIDATION_ERROR"
    message = "Request validation failed."


class InvalidJoinCodeError(AppError):
    status_code = 400
    code = "INVALID_JOIN_CODE"
    message = "Invalid or expired join code."


class DisplayNameTakenError(AppError):
    status_code = 409
    code = "DISPLAY_NAME_TAKEN"
    message = "Display name is already taken in this group."


class GroupFullError(AppError):
    status_code = 409
    code = "GROUP_FULL"
    message = "Group has reached its maximum member limit."


class GroupNotOpenError(AppError):
    status_code = 409
    code = "GROUP_NOT_OPEN"
    message = "Group is no longer open."


class OwnerCannotLeaveError(AppError):
    status_code = 409
    code = "OWNER_CANNOT_LEAVE"
    message = "Group owner cannot leave while other active members remain."


class GroupEmptyError(AppError):
    status_code = 409
    code = "GROUP_EMPTY"
    message = "Cannot finalize a group with no cart items."


class ItemNotInRestaurantError(AppError):
    status_code = 422
    code = "ITEM_NOT_IN_RESTAURANT"
    message = "Menu item does not belong to this group's restaurant."


class PriceUnavailableError(AppError):
    status_code = 503
    code = "PRICE_UNAVAILABLE"
    message = "Menu item is currently unavailable."


class PartnerAuthNotConfiguredError(AppError):
    status_code = 503
    code = "PARTNER_AUTH_NOT_CONFIGURED"
    message = "Partner authentication is not configured on this server."


class InvalidStateTransitionError(AppError):
    status_code = 409
    code = "INVALID_STATE_TRANSITION"
    message = "Requested combo state transition is not permitted."


class ComboNotApplicableError(AppError):
    status_code = 409
    code = "COMBO_NOT_APPLICABLE"
    message = "Combo cannot be applied to the current group cart."


class ComboAlreadyAppliedError(AppError):
    status_code = 409
    code = "COMBO_ALREADY_APPLIED"
    message = "A combo is already applied to this group. Remove it before applying another."


class ProviderUnavailableError(AppError):
    status_code = 503
    code = "PROVIDER_UNAVAILABLE"
    message = "External food provider is temporarily unavailable."


class ProviderBadResponseError(AppError):
    status_code = 502
    code = "PROVIDER_BAD_RESPONSE"
    message = "External food provider returned an invalid response."


class RateLimitedError(AppError):
    status_code = 429
    code = "RATE_LIMITED"
    message = "Rate limit exceeded."

    def __init__(self, retry_after_seconds: int = 1) -> None:
        retry_after = max(1, int(retry_after_seconds))
        self.retry_after_seconds = retry_after
        super().__init__(headers={"Retry-After": str(retry_after)})


class DemoSessionLimitError(AppError):
    status_code = 429
    code = "DEMO_SESSION_LIMIT"
    message = "Active demo session limit reached."


class DatabaseBusyError(AppError):
    status_code = 503
    code = "DATABASE_BUSY"
    message = "Database is temporarily busy."


class InternalServerError(AppError):
    status_code = 500
    code = "INTERNAL_ERROR"
    message = "An unexpected error occurred."


def error_payload(code: str, message: str) -> dict[str, dict[str, str]]:
    """Build the mandatory BiteSync error envelope."""
    return {"error": {"code": code, "message": message}}


_HTTP_STATUS_MAP: dict[int, tuple[str, str]] = {
    401: ("UNAUTHORIZED", "Authentication required."),
    403: ("FORBIDDEN", "Access denied."),
    404: ("NOT_FOUND", "Resource not found."),
    405: ("METHOD_NOT_ALLOWED", "Method not allowed."),
    429: ("RATE_LIMITED", "Rate limit exceeded."),
}


def _append_vary_origin(headers: dict[str, str]) -> None:
    """Append Origin to Vary header without duplicating or corrupting values."""
    existing_key = next((key for key in headers if key.lower() == "vary"), None)
    if existing_key is None:
        headers["Vary"] = "Origin"
        return
    tokens = [part.strip() for part in headers[existing_key].split(",") if part.strip()]
    if not any(token.lower() == "origin" for token in tokens):
        tokens.append("Origin")
    headers[existing_key] = ", ".join(tokens)


def register_exception_handlers(app: FastAPI) -> None:
    """Register unified handlers that never echo inputs or stack traces."""
    from fastapi import Request
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse
    from starlette.exceptions import HTTPException as StarletteHTTPException

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(exc.code, exc.message),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request,
        _exc: RequestValidationError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=error_payload("VALIDATION_ERROR", "Request validation failed."),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        _request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        code, message = _HTTP_STATUS_MAP.get(
            exc.status_code,
            ("REQUEST_ERROR", "Request could not be processed."),
        )
        headers: dict[str, str] | None = None
        if exc.headers and "retry-after" in {k.lower() for k in exc.headers}:
            for key, value in exc.headers.items():
                if key.lower() == "retry-after":
                    headers = {"Retry-After": value}
                    break
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(code, message),
            headers=headers,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(
        request: Request,
        _exc: Exception,
    ) -> JSONResponse:
        log_event(logger, 40, "unhandled_exception", error_code="INTERNAL_ERROR")
        headers: dict[str, str] = {"X-Content-Type-Options": "nosniff"}
        _append_vary_origin(headers)

        state = getattr(getattr(request, "app", None), "state", None)
        settings = getattr(state, "settings", None)
        allowed_origin = getattr(settings, "frontend_origin", None)
        origins = request.headers.getlist("origin")
        if (
            type(allowed_origin) is str
            and allowed_origin
            and allowed_origin != "*"
            and len(origins) == 1
            and origins[0] == allowed_origin
        ):
            headers["Access-Control-Allow-Origin"] = allowed_origin

        return JSONResponse(
            status_code=500,
            content=error_payload("INTERNAL_ERROR", "An unexpected error occurred."),
            headers=headers,
        )
