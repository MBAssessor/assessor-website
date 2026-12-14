from __future__ import annotations

from dataclasses import dataclass


class ErrorClass:
    NETWORK = "network"
    TLS = "tls"
    AUTH = "auth"
    REMOTE_5XX = "remote_5xx"
    REMOTE_4XX = "remote_4xx"
    TIMEOUT = "timeout"
    RATE_LIMIT = "rate_limit"
    VALIDATION = "validation"
    BUSINESS_REJECT = "business_reject"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ErrorPolicy:
    error_class: str
    retryable: bool
    transition_to: str
    severity: str
    user_message: str
    internal_message: str
    backoff_override_seconds: int | None = None


def _norm(v: str | None) -> str:
    return str(v or "").strip().upper()


def map_error(
    *,
    provider: str,
    error_code: str | None,
    http_status: int | None = None,
    exception_name: str | None = None,
) -> ErrorPolicy:
    code = _norm(error_code)
    exc = _norm(exception_name)
    status = int(http_status) if http_status is not None else None
    provider_norm = str(provider or "").strip().lower()

    if code in {"NETWORK_DISABLED", "EMVARTAI_DISABLED", "EMVARTAI_SOAP_DISABLED"}:
        return ErrorPolicy(
            error_class=ErrorClass.NETWORK,
            retryable=False,
            transition_to="failed",
            severity="error",
            user_message="Siuntimas isjungtas konfiguroje.",
            internal_message=f"network disabled for provider={provider_norm}",
        )

    if code.startswith("TLS_") or "SSL" in exc or "CERT" in code:
        return ErrorPolicy(
            error_class=ErrorClass.TLS,
            retryable=False,
            transition_to="failed",
            severity="error",
            user_message="Saugumo sertifikato klaida.",
            internal_message=f"tls/cert failure code={code or '-'} exc={exc or '-'}",
        )

    if code in {"TIMEOUT", "REQUEST_TIMEOUT"} or "TIMEOUT" in exc:
        return ErrorPolicy(
            error_class=ErrorClass.TIMEOUT,
            retryable=True,
            transition_to="queued",
            severity="warn",
            user_message="Laikina timeout klaida, bus bandoma dar karta.",
            internal_message=f"timeout provider={provider_norm}",
        )

    if code == "HTTP_429" or status == 429:
        return ErrorPolicy(
            error_class=ErrorClass.RATE_LIMIT,
            retryable=True,
            transition_to="queued",
            severity="warn",
            user_message="Pasiektas tiekimo limitas, kartosime veliau.",
            internal_message=f"rate limit provider={provider_norm}",
            backoff_override_seconds=120,
        )

    if (status is not None and 500 <= status <= 599) or code.startswith("HTTP_5"):
        return ErrorPolicy(
            error_class=ErrorClass.REMOTE_5XX,
            retryable=True,
            transition_to="queued",
            severity="warn",
            user_message="Laikina nuotoline klaida, bus bandoma dar karta.",
            internal_message=f"remote 5xx provider={provider_norm} status={status}",
        )

    if code == "VALIDATION_ERROR":
        return ErrorPolicy(
            error_class=ErrorClass.VALIDATION,
            retryable=False,
            transition_to="rejected",
            severity="error",
            user_message="Validacijos klaida. Reikia pataisyti duomenis.",
            internal_message=f"validation reject provider={provider_norm}",
        )

    if code == "SOAP_FAULT":
        return ErrorPolicy(
            error_class=ErrorClass.BUSINESS_REJECT,
            retryable=False,
            transition_to="rejected",
            severity="error",
            user_message="Atmesta pagal nuotolinio SOAP atsakymo taisykles.",
            internal_message=f"soap fault provider={provider_norm}",
        )

    if code == "BUSINESS_REJECT":
        return ErrorPolicy(
            error_class=ErrorClass.BUSINESS_REJECT,
            retryable=False,
            transition_to="rejected",
            severity="error",
            user_message="Atmesta pagal verslo taisykles.",
            internal_message=f"business reject provider={provider_norm}",
        )

    if (status is not None and 400 <= status <= 499) or code.startswith("HTTP_4"):
        return ErrorPolicy(
            error_class=ErrorClass.REMOTE_4XX,
            retryable=False,
            transition_to="failed",
            severity="error",
            user_message="Nuotoline 4xx klaida, pakartoti nerekomenduojama.",
            internal_message=f"remote 4xx provider={provider_norm} status={status}",
        )

    return ErrorPolicy(
        error_class=ErrorClass.UNKNOWN,
        retryable=True,
        transition_to="queued",
        severity="warn",
        user_message="Laikina klaida, bus bandoma dar karta.",
        internal_message=f"unknown error provider={provider_norm} code={code or '-'}",
    )
