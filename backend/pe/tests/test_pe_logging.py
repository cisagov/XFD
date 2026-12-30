"""Tests for structured JSON logging across the PE worker and controllers."""

# Standard Python Libraries
from datetime import datetime
from io import StringIO
import json
import logging
import os
from pathlib import Path
import subprocess  # nosec B404
import sys
import unittest
from unittest.mock import MagicMock, patch

# Third-Party Libraries
from pe import (
    peAsmSyncController,
    peMailerController,
    peReportController,
    peScanController,
)
from pe_asm import asm_sync
from pe_logging import JsonFormatter
from pe_reports import report_generator

PE_ROOT = Path(__file__).resolve().parents[1]
FARGATE_ENV = {
    "PE_FARGATE_CLUSTER_NAME": "cluster",
    "PE_FARGATE_TASK_DEFINITION_NAME": "task",
    "FARGATE_SG_ID": "sg",
    "FARGATE_SUBNET_ID": "subnet",
}


class JsonFormatterTests(unittest.TestCase):
    """JsonFormatter emits one valid JSON object per log event."""

    def setUp(self):
        """Create an isolated logger writing JSON to a buffer."""
        self.stream = StringIO()
        handler = logging.StreamHandler(self.stream)
        handler.setFormatter(JsonFormatter())
        self.logger = logging.Logger("pe_test")
        self.logger.addHandler(handler)

    def _record(self):
        """Return the single emitted line parsed as JSON."""
        (line,) = self.stream.getvalue().splitlines()
        return json.loads(line)

    def test_standard_fields(self):
        """Populate standard fields without altering message or level."""
        self.logger.warning('Scan "%s"\nfailed', "DHS")
        data = self._record()
        self.assertEqual(data["level"], "WARNING")
        self.assertEqual(data["message"], 'Scan "DHS"\nfailed')
        self.assertEqual(data["logger"], "pe_test")
        self.assertEqual(data["function"], "test_standard_fields")
        self.assertIsInstance(data["line"], int)
        self.assertTrue(data["timestamp"].endswith("+00:00"))
        datetime.fromisoformat(data["timestamp"])

    @patch.dict(os.environ, {"SERVICE_TYPE": "dnstwist"})
    def test_service_type_included(self):
        """Include service_type when SERVICE_TYPE is set."""
        self.logger.info("hello")
        self.assertEqual(self._record()["service_type"], "dnstwist")

    def test_service_type_omitted_when_unavailable(self):
        """Omit service_type when SERVICE_TYPE is missing or blank."""
        for env in ({}, {"SERVICE_TYPE": " "}):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True):
                self.stream.seek(0)
                self.stream.truncate()
                self.logger.info("hello")
                self.assertNotIn("service_type", self._record())

    def test_exception_included(self):
        """Keep tracebacks inside the same JSON event."""
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            self.logger.exception("Scan failed")
        data = self._record()
        self.assertEqual(data["message"], "Scan failed")
        self.assertIn("RuntimeError: boom", data["exception"])


class ProcessLoggingTests(unittest.TestCase):
    """Real processes emit JSON on stderr."""

    def _run(self, args, **env):
        """Run Python with args and return its stderr lines parsed as JSON."""
        clean_env = {
            key: value
            for key, value in os.environ.items()
            if key not in ("SERVICE_TYPE", "SERVICE_QUEUE_URL")
        }
        clean_env["PYTHONPATH"] = os.pathsep.join([str(PE_ROOT / "src"), str(PE_ROOT)])
        result = subprocess.run(  # nosec B603
            [sys.executable, *args],
            env={**clean_env, **env},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        return [json.loads(line) for line in result.stderr.splitlines()]

    def test_worker(self):
        """Emit JSON from pe_worker.py, with and without SERVICE_TYPE."""
        script = str(PE_ROOT / "worker" / "pe_worker.py")
        (data,) = self._run([script], SERVICE_TYPE="shodan")
        self.assertEqual(data["message"], "SERVICE_QUEUE_URL is not set. Exiting.")
        self.assertEqual(data["level"], "ERROR")
        self.assertEqual(data["service_type"], "shodan")

        (data,) = self._run([script])
        self.assertNotIn("service_type", data)

    def test_pe_source_subprocess(self):
        """Emit JSON from the pe-source process the worker launches."""
        records = self._run(
            ["-m", "pe_source.pe_scripts", "not-a-scan"],
            SERVICE_TYPE="shodan",
            PE_LOG_TO_STDERR="1",
        )
        self.assertEqual(records[-1]["message"], "Unsupported scan type: not-a-scan")
        self.assertEqual(records[-1]["service_type"], "shodan")


class ConsoleFormatterTests(unittest.TestCase):
    """Report and ASM Sync console handlers use JSON."""

    def test_console_handlers_use_json(self):
        """Attach a JsonFormatter to the stderr handler."""
        for module in (report_generator, asm_sync):
            root = logging.Logger("root")
            with self.subTest(module=module.__name__), patch.object(
                module.logging, "getLogger", return_value=root
            ):
                module._configure_console_logging("info")
                (handler,) = root.handlers
                self.assertIsInstance(handler.formatter, JsonFormatter)


class ControllerLoggingTests(unittest.TestCase):
    """All four controllers log JSON when running in Lambda."""

    def _invoke(self, controller, env):
        """Invoke a controller that fails validation; return its raw log text."""
        stream = StringIO()
        handler = logging.StreamHandler(stream)
        handler.terminator = ""  # Lambda's handler adds no newline
        handler.setFormatter(logging.Formatter("PLAIN %(message)s\n"))
        root = logging.getLogger()
        with patch.object(root, "handlers", [handler]), patch.dict(
            os.environ, env
        ), patch.object(controller, "run", side_effect=ValueError("bad")):
            response = controller.handler({}, None)
        self.assertEqual(response["statusCode"], 400)
        return stream.getvalue()

    def test_controllers(self):
        """Emit JSON in Lambda and leave host logging alone elsewhere."""
        for controller in (
            peScanController,
            peReportController,
            peMailerController,
            peAsmSyncController,
        ):
            with self.subTest(controller=controller.__name__):
                output = self._invoke(controller, {"AWS_LAMBDA_FUNCTION_NAME": "pe"})
                self.assertTrue(output.endswith("\n"))
                data = json.loads(output)
                self.assertEqual(data["level"], "ERROR")
                self.assertEqual(data["message"], "Validation error: bad")

                output = self._invoke(controller, {"AWS_LAMBDA_FUNCTION_NAME": ""})
                self.assertEqual(output, "PLAIN Validation error: bad\n")


class ServiceTypeTests(unittest.TestCase):
    """Dedicated controllers pass SERVICE_TYPE to the tasks they start."""

    def test_tasks_receive_service_type(self):
        """Set SERVICE_TYPE for Fargate tasks and local containers."""
        report = {"soc_med_included": False}
        cases = (
            (
                "reports",
                peReportController.start_fargate_report_tasks,
                peReportController.start_local_docker_report_task,
                ("2026-01-15", "DHS"),
                report,
            ),
            (
                "mailer",
                peMailerController.start_fargate_mailer_task,
                peMailerController.start_local_docker_mailer_task,
                ("2026-01-15", "DHS"),
                {},
            ),
            (
                "asmsync",
                peAsmSyncController.start_fargate_asmsync_tasks,
                peAsmSyncController.start_local_docker_asmsync_task,
                ("enumerate", "DHS", "key"),
                {},
            ),
        )
        for expected, start_fargate, start_local, args, kwargs in cases:
            docker = MagicMock()
            with self.subTest(service=expected), patch.dict(
                os.environ, FARGATE_ENV
            ), patch.dict(sys.modules, {"docker": docker}), patch(
                "boto3.client"
            ) as client:
                run_task = client.return_value.run_task
                run_task.return_value = {"tasks": [{}]}
                start_fargate(*args, **kwargs)
                overrides = run_task.call_args.kwargs["overrides"]
                environment = overrides["containerOverrides"][0]["environment"]
                self.assertIn({"name": "SERVICE_TYPE", "value": expected}, environment)

                start_local(*args, **kwargs)
                run = docker.from_env.return_value.containers.run
                self.assertEqual(
                    run.call_args.kwargs["environment"]["SERVICE_TYPE"], expected
                )


if __name__ == "__main__":
    unittest.main()
