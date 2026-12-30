"""Structured JSON logging shared by the PE worker, scans, and controllers.

Field names match xfd_django.helpers.log_helpers.JsonFormatter so PE and XFD
logs can be queried the same way in CloudWatch Logs Insights. That module is
not importable here because the PE worker image does not include xfd_django.
"""

# Standard Python Libraries
from datetime import datetime, timezone
import json
import logging
import os


class JsonFormatter(logging.Formatter):
    """Format log records as single-line JSON for CloudWatch Logs Insights."""

    def format(self, record: logging.LogRecord) -> str:
        """Format a log record as a JSON string."""
        log_record = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "function": record.funcName,
            "line": record.lineno,
            "message": record.getMessage(),
        }

        # Omitted, rather than null, when the environment does not provide it
        service_type = os.getenv("SERVICE_TYPE", "").strip()
        if service_type:
            log_record["service_type"] = service_type

        # Set by the Lambda runtime; keeps controller logs traceable per request
        request_id = getattr(record, "aws_request_id", None)
        if request_id:
            log_record["aws_request_id"] = request_id

        # Preserve stack traces for exception logs
        if record.exc_info:
            log_record["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            log_record["stack_info"] = self.formatStack(record.stack_info)

        # default=str keeps a non-serializable value from breaking the log call
        return json.dumps(log_record, default=str)


class LambdaJsonFormatter(JsonFormatter):
    """JsonFormatter for Lambda's handler, which adds no newline of its own."""

    def format(self, record: logging.LogRecord) -> str:
        """Format a log record as a newline-terminated JSON string."""
        return super().format(record) + "\n"


def configure_lambda_logging() -> None:
    """Switch the Lambda runtime's own root log handlers to JSON output.

    The runtime installs its handler before our code runs, which makes
    logging.basicConfig() a no-op, so change the formatter in place. Does
    nothing outside Lambda, where the host process owns its logging setup.
    """
    if not os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
        return
    for handler in logging.getLogger().handlers:
        if not isinstance(handler.formatter, LambdaJsonFormatter):
            handler.setFormatter(LambdaJsonFormatter())
