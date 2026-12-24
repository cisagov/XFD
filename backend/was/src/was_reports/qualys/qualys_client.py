"""Qualys API client boundary for WAS report generation."""

# Future Python Libraries
from __future__ import annotations

# Standard Python Libraries
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import wraps
import hashlib
import logging
import os
import random
import sys
import time
from typing import Any, Callable, Iterator, ParamSpec, TypeVar, cast
from urllib.parse import urlsplit, urlunsplit

# Third-Party Libraries
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from lxml import etree  # nosec B410
import requests
from was_reports.utils.capacity_telemetry import emit_metric
from was_reports.utils.env import getenv
from was_reports.utils.logging_config import exception_details
from was_reports.utils.operation_cancellation import (
    OperationCancelledError,
    cancellable_sleep,
    raise_if_operation_cancelled,
)

# First-Party Libraries
from was_reports.utils.qualys_config import (
    QualysCredentials,
    load_qualys_credentials_from_environment,
)

LOGGER = logging.getLogger(__name__)
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
RETRY_SAFE_ENDPOINT_PREFIXES = frozenset({"count", "download", "search", "status"})
SENSITIVE_XML_NAMES = frozenset(
    {
        "api_key",
        "apikey",
        "authorization",
        "credential",
        "credentials",
        "password",
        "secret",
        "token",
        "username",
    }
)
SAFE_RESPONSE_HEADERS = frozenset(
    {
        "content-type",
        "date",
        "retry-after",
        "x-amzn-requestid",
        "x-correlation-id",
        "x-powered-by",
        "x-request-id",
    }
)
OperationResult = TypeVar("OperationResult")
CommandArguments = ParamSpec("CommandArguments")
QUALYS_INVALID_CREDENTIALS_EXIT_CODE = 77


@dataclass(frozen=True)
class CredentialAlert:
    """Carry the current command's approved delivery scope across cleanup."""

    batch_id: str | None = None
    override_recipients: str | None = None
    source_email: str | None = None
    replay_id: str | None = None


_credential_alert: ContextVar[CredentialAlert | None] = ContextVar(
    "credential_alert", default=None
)


def configure_credential_alert(
    *,
    enabled: bool = True,
    batch_id: str | None = None,
    override_recipients: str | None = None,
    source_email: str | None = None,
    replay_id: str | None = None,
) -> None:
    """Restrict a CLI alert to the parsed batch, sender and analyst selection."""
    if _credential_alert.get() is not None:
        _credential_alert.set(
            CredentialAlert(batch_id, override_recipients, source_email, replay_id)
            if enabled
            else None
        )


def notify_credential_failure() -> None:
    """Attempt the command's alert once without replacing its credential error."""
    alert = _credential_alert.get()
    if alert is None:
        return
    # A batch may report the failure before finalization and again at CLI exit.
    _credential_alert.set(None)
    try:
        # Lazy import keeps the client independent of the mailer during startup.
        # Third-Party Libraries
        from was_reports.reporting.analyst_summaries import send_credential_alert

        send_credential_alert(
            batch_id=alert.batch_id,
            override_recipients=alert.override_recipients,
            source_email=alert.source_email,
            replay_id=alert.replay_id,
        )
    except Exception as error:
        # SES and database errors can contain private values.
        LOGGER.error(
            "Qualys credential alert delivery could not be confirmed (%s).",
            type(error).__name__,
        )


class QualysInvalidCredentialsError(Exception):
    """Stop the entire task when Qualys explicitly rejects the credentials."""

    def __init__(self, *, creation_uncertain: bool = False) -> None:
        """Preserve the reconciliation marker if an earlier create may have succeeded."""
        message = (
            "Qualys returned INVALID_CREDENTIALS. The Qualys API user credentials "
            "are invalid. The password is likely expired or incorrect. Check the "
            "credentials before attempting any further Qualys API tasks."
        )
        if creation_uncertain:
            message += " Qualys report creation outcome is uncertain. Reconcile before retrying."
        super().__init__(message)


@contextmanager
def preserve_credential_failure(original_error: BaseException | None) -> Iterator[None]:
    """Keep exit 77 if cleanup or failure recording also fails.

    Other bookkeeping failures propagate normally. Log only the secondary
    exception type because database messages may include sensitive values.
    """
    if not isinstance(original_error, QualysInvalidCredentialsError):
        yield
        return
    try:
        yield
    except Exception as recording_error:
        LOGGER.error(
            "Cleanup or failure recording failed after Qualys rejected credentials (%s). "
            "Check the affected tracker, batch or report before resuming.",
            type(recording_error).__name__,
        )
        raise original_error from None


def qualys_command(
    command: Callable[CommandArguments, int],
) -> Callable[CommandArguments, int]:
    """Report a credential rejection on stderr and signal the parent coordinator."""

    @wraps(command)
    def run_command(
        *args: CommandArguments.args, **kwargs: CommandArguments.kwargs
    ) -> int:
        """Preserve all other command results and exceptions."""
        # Coordinated children must return 77 immediately. The coordinator
        # owns the recipient override and cancels peers before sending.
        delegated = os.environ.get("WAS_ANALYST_BATCH_ID") and os.environ.get(
            "WAS_LOG_ROLE"
        ) in {"tracker", "worker"}
        token = _credential_alert.set(None if delegated else CredentialAlert())
        try:
            return command(*args, **kwargs)
        except QualysInvalidCredentialsError as error:
            sys.stderr.write("{}\n".format(error))
            notify_credential_failure()
            return QUALYS_INVALID_CREDENTIALS_EXIT_CODE
        finally:
            _credential_alert.reset(token)

    return run_command


def _environment_integer(name: str, default: int, minimum: int = 1) -> int:
    """Return a validated integer retry setting from the environment."""
    raw_value = getenv(name, str(default))
    try:
        value = int(raw_value) if raw_value is not None else default
    except ValueError as error:
        raise ValueError("{} must be an integer.".format(name)) from error
    if value < minimum:
        raise ValueError("{} must be at least {}.".format(name, minimum))
    return value


def _environment_float(name: str, default: float, minimum: float = 0.0) -> float:
    """Return a validated floating-point retry setting from the environment."""
    raw_value = getenv(name, str(default))
    try:
        value = float(raw_value) if raw_value is not None else default
    except ValueError as error:
        raise ValueError("{} must be numeric.".format(name)) from error
    if value < minimum:
        raise ValueError("{} must be at least {}.".format(name, minimum))
    return value


@dataclass(frozen=True)
class QualysRetryPolicy:
    """Bounded retry and timeout settings for Qualys API operations."""

    max_attempts: int = 4
    request_timeout_seconds: float = 60.0
    authentication_retry_delay_seconds: float = 5.0
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 30.0
    jitter_ratio: float = 0.25

    @classmethod
    def from_environment(cls) -> QualysRetryPolicy:
        """Load validated Qualys retry settings from environment variables."""
        policy = cls(
            max_attempts=_environment_integer("WAS_QUALYS_MAX_ATTEMPTS", 4),
            request_timeout_seconds=_environment_float(
                "WAS_QUALYS_REQUEST_TIMEOUT_SECONDS",
                120.0,
                minimum=0.1,
            ),
            authentication_retry_delay_seconds=_environment_float(
                "WAS_QUALYS_AUTH_RETRY_DELAY_SECONDS",
                5.0,
                minimum=0.1,
            ),
            base_delay_seconds=_environment_float(
                "WAS_QUALYS_RETRY_BASE_DELAY_SECONDS",
                1.0,
            ),
            max_delay_seconds=_environment_float(
                "WAS_QUALYS_RETRY_MAX_DELAY_SECONDS",
                30.0,
            ),
            jitter_ratio=_environment_float(
                "WAS_QUALYS_RETRY_JITTER_RATIO",
                0.25,
            ),
        )
        if policy.max_delay_seconds < policy.base_delay_seconds:
            raise ValueError(
                "WAS_QUALYS_RETRY_MAX_DELAY_SECONDS must be greater than or "
                "equal to WAS_QUALYS_RETRY_BASE_DELAY_SECONDS."
            )
        return policy


class TimeoutSession:
    """Requests session that applies a default timeout to every operation."""

    def __init__(self, timeout_seconds: float):
        """Initialize the session with a required default timeout."""
        self._session = requests.Session()
        self._timeout_seconds = timeout_seconds

    @property
    def auth(self) -> Any:
        """Return authentication configured on the wrapped requests session."""
        return self._session.auth

    @auth.setter
    def auth(self, value: Any) -> None:
        """Set authentication on the wrapped requests session."""
        self._session.auth = value

    def get(self, url: str, **kwargs: Any) -> requests.Response:
        """Send a GET request using the configured default timeout."""
        kwargs.setdefault("timeout", self._timeout_seconds)
        response = self._session.get(url, **kwargs)
        response.raise_for_status()
        return response

    def post(self, url: str, **kwargs: Any) -> requests.Response:
        """Send a POST request using the configured default timeout."""
        kwargs.setdefault("timeout", self._timeout_seconds)
        response = self._session.post(url, **kwargs)
        response.raise_for_status()
        return response


@dataclass(frozen=True)
class QualysRequest:
    """Description of one Qualys API request."""

    endpoint: str
    payload: str | None = None
    http_method: str | None = None
    retry_safe: bool | None = None


def _xml_name(value: str) -> str:
    """Return a lowercase XML name without a namespace prefix."""
    return value.rsplit("}", 1)[-1].lower().replace("-", "_")


class QualysResponseCheck:
    """Inspect the QPS envelope without parsing a downloaded report or PDF."""

    def __init__(self) -> None:
        """Keep parser state across chunks, disabling DTD loading and expansion."""
        self._parser = etree.XMLPullParser(
            events=("start", "end"),
            resolve_entities=False,
            load_dtd=False,
            no_network=True,
        )

    def feed(self, chunk: bytes | str) -> bool:
        """Raise on rejection and return whether more envelope bytes are needed."""
        if self._parser is None or not chunk:
            return self._parser is not None
        try:
            for offset in range(0, len(chunk), 4096):
                block = chunk[offset : offset + 4096]
                self._parser.feed(
                    block.encode("utf-8") if isinstance(block, str) else block
                )
                if self._finished():
                    self._parser = None
                    return False
        except etree.XMLSyntaxError:
            # Non-XML and malformed responses retain their existing handling.
            self._parser = None
        return self._parser is not None

    def _finished(self) -> bool:
        """Stop at the service code or an unrelated root, ignoring embedded findings."""
        for event, element in self._parser.read_events():
            parent = element.getparent()
            name = _xml_name(element.tag)
            if parent is None:
                if name != "serviceresponse" or event == "end":
                    return True
            elif parent.getparent() is None and event == "end":
                if name == "responsecode":
                    if (element.text or "").strip() == "INVALID_CREDENTIALS":
                        raise QualysInvalidCredentialsError() from None
                    return True
                element.clear()
        return False


def sanitized_qualys_payload(payload: str | None) -> str | None:
    """Return reproducible request XML with credential-like values removed."""
    if payload is None:
        return None
    try:
        root = ElementTree.fromstring(payload, forbid_dtd=True)
    except (ElementTree.ParseError, DefusedXmlException):
        payload_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        return "<invalid-xml sha256={}>".format(payload_hash)

    for element in root.iter():
        element_name = _xml_name(element.tag)
        field_name = ""
        for attribute_name, attribute_value in element.attrib.items():
            normalized_attribute = _xml_name(attribute_name)
            if normalized_attribute == "field":
                field_name = attribute_value.lower().replace("-", "_")
            if normalized_attribute in SENSITIVE_XML_NAMES:
                element.attrib[attribute_name] = "REDACTED"
        if element_name in SENSITIVE_XML_NAMES or field_name in SENSITIVE_XML_NAMES:
            element.text = "REDACTED"
            for child in element:
                child.text = "REDACTED"
    serialized_payload = ElementTree.tostring(root, encoding="unicode")
    for variable_name in ("WAS_QUALYS_USERNAME", "WAS_QUALYS_PASSWORD"):
        secret_value = getenv(variable_name)
        if secret_value:
            serialized_payload = serialized_payload.replace(secret_value, "REDACTED")
    return serialized_payload


def _safe_request_url(url: str) -> str:
    """Return a request URL without credentials, fragments, or query values."""
    parsed_url = urlsplit(url)
    hostname = parsed_url.hostname or ""
    if ":" in hostname and not hostname.startswith("["):
        hostname = "[{}]".format(hostname)
    netloc = hostname
    if parsed_url.port is not None:
        netloc = "{}:{}".format(netloc, parsed_url.port)
    return urlunsplit(
        (
            parsed_url.scheme,
            netloc,
            parsed_url.path,
            "",
            "",
        )
    )


def _prepared_request(error: Exception) -> requests.PreparedRequest | None:
    """Return the exact prepared request retained by a requests exception."""
    if not isinstance(error, requests.RequestException):
        return None
    if error.request is not None:
        return cast(requests.PreparedRequest, error.request)
    if error.response is not None:
        return cast(requests.PreparedRequest, error.response.request)
    return None


def _request_body_bytes(payload: Any) -> bytes | None:
    """Return exact request bytes for content-free size and hash metadata."""
    if payload is None:
        return None
    if isinstance(payload, bytes):
        return payload
    if isinstance(payload, str):
        return payload.encode("utf-8")
    return str(payload).encode("utf-8")


def _safe_endpoint(endpoint: str) -> str:
    """Return an endpoint path without query or fragment content."""
    return urlsplit(endpoint).path


def _fallback_qualys_url(endpoint: str) -> str:
    """Return the expected URL when an exception has no prepared request."""
    safe_endpoint = _safe_endpoint(endpoint)
    api_version = "1.0" if safe_endpoint.lstrip("/").startswith("search/am/") else "3.0"
    return "${{WAS_QUALYS_HOSTNAME%/}}/qps/rest/{}/{}".format(
        api_version,
        safe_endpoint.lstrip("/"),
    )


def qualys_replay_command(
    qualys_request: QualysRequest,
    error: Exception | None = None,
) -> str:
    """Return safe request metadata without logging request content."""
    prepared_request = _prepared_request(error) if error is not None else None
    method = prepared_request.method if prepared_request is not None else None
    if method is None:
        method = qualys_request.http_method
    if method is None:
        method = "POST" if qualys_request.payload is not None else "GET"
    payload_bytes = _request_body_bytes(qualys_request.payload)
    if prepared_request is not None:
        payload_bytes = _request_body_bytes(prepared_request.body)
    request_url = _fallback_qualys_url(qualys_request.endpoint)
    if prepared_request is not None and prepared_request.url:
        request_url = _safe_request_url(prepared_request.url)
    if payload_bytes is None:
        payload_metadata = "request body=none"
    else:
        payload_metadata = "request body bytes={}; request body sha256={}".format(
            len(payload_bytes),
            hashlib.sha256(payload_bytes).hexdigest(),
        )
    return "method={}; url={}; {}".format(
        method.upper(),
        request_url,
        payload_metadata,
    )


def qualys_failure_response_summary(error: Exception) -> str:
    """Return response metadata and a body hash for a failed request."""
    if not isinstance(error, requests.RequestException) or error.response is None:
        return "No HTTP response was received."

    response = error.response
    safe_headers = []
    for name, value in response.headers.items():
        if name.lower() in SAFE_RESPONSE_HEADERS:
            safe_headers.append("{}={}".format(name, value))
    header_summary = ", ".join(sorted(safe_headers)) or "none"
    response_body = response.content or b""
    return (
        "HTTP status={}; safe headers={}; response body bytes={}; "
        "response body sha256={}"
    ).format(
        response.status_code,
        header_summary,
        len(response_body),
        hashlib.sha256(response_body).hexdigest(),
    )


def is_retry_safe(qualys_request: QualysRequest) -> bool:
    """Return whether repeating a Qualys request cannot create a side effect."""
    if qualys_request.retry_safe is not None:
        return qualys_request.retry_safe
    if (qualys_request.http_method or "").lower() == "get":
        return True
    endpoint_root = (
        _safe_endpoint(qualys_request.endpoint).lstrip("/").split("/", 1)[0].lower()
    )
    return endpoint_root in RETRY_SAFE_ENDPOINT_PREFIXES


def _retry_after_seconds(error: Exception) -> float | None:
    """Return a server-requested retry delay from an HTTP error when present."""
    if not isinstance(error, requests.HTTPError) or error.response is None:
        return None
    raw_value = error.response.headers.get("Retry-After")
    if not raw_value:
        return None
    try:
        delay_seconds = float(raw_value)
    except ValueError:
        try:
            retry_time = parsedate_to_datetime(raw_value)
        except (TypeError, ValueError, OverflowError):
            return None
        if retry_time.tzinfo is None:
            retry_time = retry_time.replace(tzinfo=timezone.utc)
        delay_seconds = (retry_time - datetime.now(timezone.utc)).total_seconds()
    return max(0.0, delay_seconds)


def _is_retryable_error(error: Exception) -> bool:
    """Return whether an exception represents a transient Qualys failure."""
    if isinstance(error, requests.exceptions.SSLError):
        return False
    if isinstance(error, (requests.ConnectionError, requests.Timeout)):
        return True
    if not isinstance(error, requests.HTTPError) or error.response is None:
        return False
    return error.response.status_code in RETRYABLE_STATUS_CODES


def _is_authentication_error(error: Exception) -> bool:
    """Return whether Qualys rejected one request with HTTP 401."""
    return (
        isinstance(error, requests.HTTPError)
        and error.response is not None
        and error.response.status_code == 401
    )


def _retry_delay_seconds(
    error: Exception,
    failed_attempt: int,
    policy: QualysRetryPolicy,
    random_function: Callable[[], float],
) -> float:
    """Calculate capped exponential backoff with jitter and Retry-After support."""
    exponential_delay = policy.base_delay_seconds * (2 ** (failed_attempt - 1))
    jitter = exponential_delay * policy.jitter_ratio * random_function()
    calculated_delay = exponential_delay + jitter
    retry_after = _retry_after_seconds(error)
    if retry_after is not None:
        calculated_delay = max(calculated_delay, retry_after)
    return min(calculated_delay, policy.max_delay_seconds)


def execute_retryable_operation(
    operation: Callable[[], OperationResult],
    operation_name: str,
    policy: QualysRetryPolicy,
    sleep_function: Callable[[float], None] = time.sleep,
    random_function: Callable[[], float] = random.random,
) -> OperationResult:
    """Execute a read-safe Qualys operation with bounded transient retries."""
    authentication_retry_used = False
    for attempt in range(1, policy.max_attempts + 1):
        raise_if_operation_cancelled()
        try:
            result = operation()
            raise_if_operation_cancelled()
            return result
        except OperationCancelledError:
            raise
        except Exception as error:
            authentication_failure = _is_authentication_error(error)
            if authentication_failure:
                if authentication_retry_used or attempt >= policy.max_attempts:
                    raise
                authentication_retry_used = True
                delay_seconds = policy.authentication_retry_delay_seconds
                LOGGER.warning(
                    "Qualys authentication was rejected during %s on attempt %d. "
                    "Retrying once in %.2f seconds.",
                    operation_name,
                    attempt,
                    delay_seconds,
                )
                cancellable_sleep(delay_seconds, sleep_function=sleep_function)
                continue
            if not _is_retryable_error(error) or attempt >= policy.max_attempts:
                raise
            delay_seconds = _retry_delay_seconds(
                error=error,
                failed_attempt=attempt,
                policy=policy,
                random_function=random_function,
            )
            LOGGER.warning(
                "Transient Qualys failure during %s on attempt %d of %d. "
                "Retrying in %.2f seconds.",
                operation_name,
                attempt,
                policy.max_attempts,
                delay_seconds,
            )
            cancellable_sleep(delay_seconds, sleep_function=sleep_function)
    raise RuntimeError("Qualys retry loop exited unexpectedly.")


class QualysClient:
    """Retry-aware wrapper around the Qualys API connector."""

    def __init__(
        self,
        connection: Any,
        retry_policy: QualysRetryPolicy | None = None,
        sleep_function: Callable[[float], None] = time.sleep,
        random_function: Callable[[], float] = random.random,
    ):
        """Initialize the client with a Qualys API connection."""
        self._connection = connection
        self._retry_policy = retry_policy or QualysRetryPolicy()
        self._sleep_function = sleep_function
        self._random_function = random_function

    def request(self, qualys_request: QualysRequest) -> str:
        """Execute a Qualys request, retrying only read-safe transient failures."""
        raise_if_operation_cancelled()
        started = time.monotonic()
        endpoint_label = _safe_endpoint(qualys_request.endpoint)
        LOGGER.info("Requesting Qualys %s.", endpoint_label)
        attempt_number = 0

        def perform_request() -> str:
            """Measure each HTTP attempt without recording payloads or credentials."""
            nonlocal attempt_number
            attempt_number += 1
            attempt_started = time.monotonic()
            outcome = "success"
            http_status = None
            try:
                result = self._request_once(qualys_request)
                QualysResponseCheck().feed(result)
                return result
            except Exception as error:
                outcome = type(error).__name__
                response = getattr(error, "response", None)
                http_status = getattr(response, "status_code", None)
                if isinstance(error, requests.HTTPError) and response is not None:
                    QualysResponseCheck().feed(response.content)
                raise
            finally:
                emit_metric(
                    "qualys_attempt",
                    endpoint=endpoint_label,
                    attempt_number=attempt_number,
                    duration_seconds=time.monotonic() - attempt_started,
                    outcome=outcome,
                    http_status=http_status,
                )

        try:
            if not is_retry_safe(qualys_request):
                result = perform_request()
            else:
                result = execute_retryable_operation(
                    operation=perform_request,
                    operation_name=endpoint_label,
                    policy=self._retry_policy,
                    sleep_function=self._sleep_function,
                    random_function=self._random_function,
                )
        except QualysInvalidCredentialsError:
            LOGGER.error(
                "Qualys %s rejected the API credentials.",
                endpoint_label,
                extra={"event": "qualys_request_failed"},
            )
            raise
        except OperationCancelledError:
            LOGGER.info(
                "Qualys %s cancelled by operator after %.1f seconds.",
                endpoint_label,
                time.monotonic() - started,
            )
            raise
        except Exception as error:
            LOGGER.warning(
                "Qualys %s failed after %.1f seconds: %s.",
                endpoint_label,
                time.monotonic() - started,
                exception_details(error),
                extra={"event": "qualys_request_failed"},
            )
            LOGGER.error(
                "Qualys failure request metadata, content omitted: %s",
                qualys_replay_command(qualys_request, error=error),
                extra={"event": "qualys_replay_available"},
            )
            LOGGER.error(
                "Qualys failure response evidence: %s",
                qualys_failure_response_summary(error),
                extra={"event": "qualys_failure_evidence"},
            )
            raise
        LOGGER.info(
            "Qualys %s completed in %.1f seconds.",
            endpoint_label,
            time.monotonic() - started,
        )
        raise_if_operation_cancelled()
        return result

    def _request_once(self, qualys_request: QualysRequest) -> str:
        """Execute one request through the Qualys connector interface."""
        if qualys_request.payload is None and qualys_request.http_method is None:
            return self._connection.request(qualys_request.endpoint)

        if qualys_request.http_method is None:
            return self._connection.request(
                qualys_request.endpoint,
                qualys_request.payload,
            )

        if qualys_request.payload is None:
            return self._connection.request(
                qualys_request.endpoint,
                http_method=qualys_request.http_method,
            )

        return self._connection.request(
            qualys_request.endpoint,
            qualys_request.payload,
            http_method=qualys_request.http_method,
        )


def create_qualys_client(
    credentials: QualysCredentials | None = None,
    retry_policy: QualysRetryPolicy | None = None,
) -> QualysClient:
    """Create a Qualys client directly from environment-backed credentials."""
    resolved_credentials = credentials or load_qualys_credentials_from_environment()
    resolved_retry_policy = retry_policy or QualysRetryPolicy.from_environment()
    # Third-Party Libraries
    from qualysapi.connector import QGConnector

    logging.getLogger("qualysapi.connector").disabled = True
    connection = QGConnector(
        auth=(resolved_credentials.username, resolved_credentials.password),
        server=resolved_credentials.hostname,
        max_retries=0,
    )
    connection.session = TimeoutSession(
        timeout_seconds=resolved_retry_policy.request_timeout_seconds
    )
    return QualysClient(connection, retry_policy=resolved_retry_policy)
