"""Typed error hierarchy mapped to the consistent API error format {error: {code, message, details}}."""

from __future__ import annotations

from typing import Any


class OmnibrainError(Exception):
    status_code = 500
    code = "internal_error"
    retryable = False

    def __init__(self, message: str = "", details: dict[str, Any] | None = None) -> None:
        super().__init__(message or self.code)
        self.message = message or self.code
        self.details = details or {}


class ValidationFailed(OmnibrainError):
    status_code, code = 400, "validation_error"


class Unauthenticated(OmnibrainError):
    status_code, code = 401, "unauthenticated"


class StepUpRequired(OmnibrainError):
    status_code, code = 401, "step_up_required"


class Forbidden(OmnibrainError):
    status_code, code = 403, "forbidden"


class NotFound(OmnibrainError):
    status_code, code = 404, "not_found"


class Conflict(OmnibrainError):
    status_code, code = 409, "conflict"


class PreconditionFailed(OmnibrainError):
    status_code, code = 412, "precondition_failed"


class PayloadTooLarge(OmnibrainError):
    status_code, code = 413, "payload_too_large"


class UnsupportedMedia(OmnibrainError):
    status_code, code = 415, "unsupported_media_type"


class RateLimited(OmnibrainError):
    status_code, code, retryable = 429, "rate_limited", True


class BudgetExhausted(OmnibrainError):
    status_code, code = 402, "budget_exhausted"


class PolicyDenied(OmnibrainError):
    status_code, code = 403, "policy_denied"


class KillSwitchActive(OmnibrainError):
    status_code, code = 423, "kill_switch_active"


class ExternalDependencyMissing(OmnibrainError):
    status_code, code = 503, "external_dependency_missing"


class TransientError(OmnibrainError):
    status_code, code, retryable = 503, "transient_error", True


# Error classes from the platform defaults (13.7): validation, permission, transient, data, model.
def error_class(exc: BaseException) -> str:
    if isinstance(exc, ValidationFailed):
        return "validation"
    if isinstance(exc, (Forbidden, PolicyDenied, Unauthenticated)):
        return "permission"
    if isinstance(exc, (TransientError, RateLimited, TimeoutError, ConnectionError)):
        return "transient"
    if isinstance(exc, BudgetExhausted):
        return "budget"
    return "internal"
