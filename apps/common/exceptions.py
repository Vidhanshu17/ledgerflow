from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import exception_handler


class DomainError(Exception):
    """Base exception for business-rule violations in the service layer."""

    default_code = "domain_error"
    http_status = status.HTTP_400_BAD_REQUEST

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.message = message
        self.code = code or self.default_code


class IdempotencyConflictError(DomainError):
    default_code = "idempotency_conflict"
    http_status = status.HTTP_409_CONFLICT


class InsufficientCreditsError(DomainError):
    default_code = "insufficient_credits"
    http_status = status.HTTP_422_UNPROCESSABLE_ENTITY


class LedgerImbalanceError(DomainError):
    default_code = "ledger_imbalance"
    http_status = status.HTTP_422_UNPROCESSABLE_ENTITY


class ImmutableLedgerError(DomainError):
    default_code = "immutable_ledger_violation"
    http_status = status.HTTP_409_CONFLICT


class MissingIdempotencyKeyAPIException(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "The Idempotency-Key header is required for this endpoint."
    default_code = "missing_idempotency_key"


def custom_exception_handler(exc, context):
    if isinstance(exc, DomainError):
        return Response(
            {"error": {"code": exc.code, "message": exc.message}},
            status=exc.http_status,
        )
    return exception_handler(exc, context)
