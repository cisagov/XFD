"""Tests for peScanController scan/org resolution."""
# Standard Python Libraries
import json
import os
import unittest
from unittest.mock import MagicMock, mock_open, patch

# Third-Party Libraries
from botocore.exceptions import ClientError
from pe import peScanController
from pe.peScanController import (
    queue_name_for_scan,
    queue_url_for_scan,
    resolve_orgs,
    resolve_scans,
    run,
)


class QueueNameTests(unittest.TestCase):
    """Verify PE queue names are separate from XFD scan queues."""

    def test_default_prefix(self):
        """PE queues should use the pe-staging prefix by default."""
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PE_QUEUE_PREFIX", None)
            self.assertEqual(
                queue_name_for_scan("dnstwist"), "pe-staging-dnstwist-queue"
            )

    def test_custom_prefix(self):
        """PE_QUEUE_PREFIX should override the default queue prefix."""
        with patch.dict(os.environ, {"PE_QUEUE_PREFIX": "pe-integration"}, clear=False):
            self.assertEqual(
                queue_name_for_scan("shodan"), "pe-integration-shodan-queue"
            )


class QueueUrlForScanTests(unittest.TestCase):
    """Verify scan queues are created before messages are sent."""

    @patch("pe.peScanController.sqs_client")
    @patch("pe.peScanController.sqs_endpoint_url", return_value=None)
    def test_aws_create_queue_before_send(self, _endpoint_mock, client_mock):
        """AWS deployments should create the queue when it does not exist yet."""
        client = MagicMock()
        client_mock.return_value = client
        client.create_queue.return_value = {
            "QueueUrl": "https://sqs.us-east-1.amazonaws.com/123/pe-staging-dnstwist-queue"
        }
        with patch.dict(os.environ, {"PE_QUEUE_PREFIX": "pe-staging"}, clear=False):
            url = queue_url_for_scan("dnstwist")
        self.assertEqual(
            url, "https://sqs.us-east-1.amazonaws.com/123/pe-staging-dnstwist-queue"
        )
        client.create_queue.assert_called_once()
        create_kwargs = client.create_queue.call_args.kwargs
        self.assertEqual(create_kwargs["QueueName"], "pe-staging-dnstwist-queue")
        self.assertEqual(create_kwargs["Attributes"]["VisibilityTimeout"], "18000")
        client.set_queue_attributes.assert_called_once()


class ResolveScansTests(unittest.TestCase):
    """Verify scan catalog resolution and taskCount overrides."""

    def test_catalog_default_count(self):
        """Use the catalog default worker count when taskCount is omitted."""
        scans = resolve_scans(["dnstwist"])
        self.assertEqual(scans[0]["scan"], "dnstwist")
        self.assertEqual(scans[0]["count"], 10)
        self.assertEqual(scans[0]["max_workers"], 50)

    def test_task_count_overrides_catalog(self):
        """The taskCount parameter should override the catalog default."""
        scans = resolve_scans(["dnstwist"], task_count=3)
        self.assertEqual(scans[0]["count"], 3)

    def test_task_count_overrides_inline(self):
        """The taskCount parameter should override inline scan config counts."""
        scans = resolve_scans([{"scan": "dnstwist", "count": 99}], task_count=2)
        self.assertEqual(scans[0]["count"], 2)

    def test_catalog_includes_flare_events(self):
        """flare_events should be available in the PE scan catalog."""
        scans = resolve_scans(["flare_events"])
        self.assertEqual(scans[0]["scan"], "flare_events")
        self.assertGreaterEqual(scans[0]["count"], 1)

    def test_asmsync_is_rejected(self):
        """Require ASM Sync requests to use the dedicated controller."""
        with self.assertRaises(ValueError):
            resolve_scans(["asmsync"])

    def test_legacy_asmsync_casing_is_rejected(self):
        """Reject the obsolete camel-case service identifier."""
        with self.assertRaises(ValueError):
            resolve_scans(["asmSync"])

    def test_unknown_scan_raises(self):
        """Unknown scan names should raise ValueError."""
        with self.assertRaises(ValueError):
            resolve_scans(["not-a-scan"])


class NormalizeLocalQueueUrlTests(unittest.TestCase):
    """Verify localhost queue URL rewriting for Docker workers."""

    def test_replaces_localhost_with_elasticmq(self):
        """Replace localhost in queue URLs with the ElasticMQ service host."""
        # Third-Party Libraries
        from pe.peScanController import normalize_local_queue_url

        with patch.dict(
            os.environ,
            {"SQS_ENDPOINT_URL": "http://elasticmq:9324"},
            clear=False,
        ):
            url = normalize_local_queue_url(
                "http://localhost:9324/000000000000/pe-staging-dnstwist-queue"
            )
            self.assertEqual(
                url, "http://elasticmq:9324/000000000000/pe-staging-dnstwist-queue"
            )


class HostBindSourceTests(unittest.TestCase):
    """Verify host bind path resolution for local dev mounts."""

    def test_reads_bind_source_from_mountinfo(self):
        """Read the host bind source from /proc/self/mountinfo."""
        # Third-Party Libraries
        from pe.peScanController import host_bind_source_for_container_path

        mount_line = (
            "1234 567 0:23 / /app/pe rw,relatime master:1 - "
            "bind /Users/dev/XFD/backend/pe rw,relatime"
        )
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PE_DEV_MOUNT_HOST", None)
            with patch("builtins.open", mock_open(read_data=mount_line)):
                host_path = host_bind_source_for_container_path("/app/pe")
        self.assertEqual(host_path, "/Users/dev/XFD/backend/pe")

    def test_env_override(self):
        """PE_DEV_MOUNT_HOST should override mountinfo discovery."""
        # Third-Party Libraries
        from pe.peScanController import host_bind_source_for_container_path

        with patch.dict(
            os.environ,
            {"PE_DEV_MOUNT_HOST": "/explicit/host/pe"},
            clear=False,
        ):
            self.assertEqual(
                host_bind_source_for_container_path("/app/pe"),
                "/explicit/host/pe",
            )


class ResolveOrgsTests(unittest.TestCase):
    """Verify org list resolution and shortcut expansion."""

    def test_explicit_orgs_pass_through(self):
        """Explicit org names should pass through unchanged."""
        self.assertEqual(resolve_orgs(["NSF", "DHS"]), ["NSF", "DHS"])

    def test_batch_shortcuts(self):
        """Batch shortcuts should pass through as a single token."""
        self.assertEqual(resolve_orgs(["all"]), ["all"])
        self.assertEqual(resolve_orgs(["DEMO"]), ["DEMO"])

    @patch("pe.peScanController.fetch_orgs_from_db")
    def test_expand_all_orgs(self, fetch_mock):
        """The all-orgs shortcut should expand to report_on orgs from the PE DB."""
        fetch_mock.return_value = ["NSF", "DHS"]
        self.assertEqual(resolve_orgs(["all-orgs"]), ["NSF", "DHS"])
        fetch_mock.assert_called_once_with(report_on=True)

    @patch("pe.peScanController.fetch_orgs_from_db")
    def test_expand_demo_orgs(self, fetch_mock):
        """demo-orgs should expand to demo orgs from the PE database."""
        fetch_mock.return_value = ["DEMO1"]
        self.assertEqual(resolve_orgs(["demo-orgs"]), ["DEMO1"])
        fetch_mock.assert_called_once_with(demo=True)

    def test_expand_shortcut_cannot_be_mixed(self):
        """Expand shortcuts cannot be combined with named orgs."""
        with self.assertRaises(ValueError):
            resolve_orgs(["all-orgs", "NSF"])


class RunKeyedScanPreflightTests(unittest.TestCase):
    """Verify keyed-scan validation happens before SQS enqueue."""

    @patch("pe.peScanController.queue_messages")
    @patch("pe.peScanController.plan_worker_keys_for_scans")
    def test_key_planning_failure_does_not_queue(self, plan_mock, queue_mock):
        """Invalid keyed scans should fail before any messages are sent."""
        plan_mock.side_effect = ValueError("FLARE_API_KEYS is empty")

        with self.assertRaises(ValueError):
            run(
                {
                    "scans": ["flare_events"],
                    "orgs": ["DHS"],
                    "queueOnly": False,
                    "tasksOnly": False,
                    "local": True,
                }
            )

        queue_mock.assert_not_called()

    @patch("pe.peScanController.start_workers", return_value={})
    @patch("pe.peScanController.queue_messages", return_value={"flare_events": 1})
    @patch(
        "pe.peScanController.plan_worker_keys_for_scans",
        return_value={"flare_events": ["k1"]},
    )
    def test_key_planning_before_queue(self, plan_mock, queue_mock, _start_mock):
        """Keyed scans should be validated before messages are enqueued."""
        result = run(
            {
                "scans": ["flare_events"],
                "orgs": ["DHS"],
                "queueOnly": False,
                "tasksOnly": False,
                "local": True,
            }
        )

        self.assertEqual(result["statusCode"], 200)
        plan_mock.assert_called_once()
        queue_mock.assert_called_once()
        self.assertLess(plan_mock.call_args, queue_mock.call_args)


class FetchOrgsFromDbTests(unittest.TestCase):
    """Verify PE database org lookup for shortcut expansion."""

    @patch("psycopg2.connect")
    def test_fetch_report_on_orgs(self, connect_mock):
        """Fetch report_on organizations from the PE database."""
        # Third-Party Libraries
        from pe.peScanController import fetch_orgs_from_db

        cursor = MagicMock()
        cursor.fetchall.return_value = [("NSF",), ("DHS",)]
        cursor_ctx = connect_mock.return_value.__enter__.return_value.cursor
        cursor_ctx.return_value.__enter__.return_value = cursor

        names = fetch_orgs_from_db(report_on=True)
        self.assertEqual(names, ["NSF", "DHS"])
        cursor.execute.assert_called_once()
        self.assertIn("report_on = true", cursor.execute.call_args[0][0])


@patch.dict(os.environ, {"IS_LOCAL": ""})
class WorkerStatusTests(unittest.TestCase):
    """Verify worker caps, launch status, and key planning."""

    def setUp(self):
        """Mock the ECS lookup, key planner, queue, and launcher."""
        for name, result in (
            ("get_active_worker_state", ({}, {})),
            ("plan_worker_keys_for_scans", {}),
            ("queue_messages", {}),
            ("start_workers", {}),
        ):
            patcher = patch.object(peScanController, name, return_value=result)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def test_top_up_reports_actual_workers_started(self):
        """Report the original request and the actual launch count."""
        occupied = {"PE_SHODAN_API_KEYS": {"k1", "k2"}}
        self.get_active_worker_state.return_value = ({"shodan": 2}, occupied)
        self.plan_worker_keys_for_scans.return_value = {"shodan": ["k3"]}
        self.start_workers.return_value = {"shodan": 1}

        response = run({"scans": ["shodan"], "orgs": ["DHS"], "taskCount": 4})

        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(
            json.loads(response["body"])["worker_status"]["shodan"],
            {"requested": 4, "already_active": 2, "max_workers": 4, "started": 1},
        )
        scans, local, planned = self.start_workers.call_args.args
        self.assertEqual(scans[0]["count"], 2)
        self.assertFalse(local)
        self.assertEqual(planned, {"shodan": ["k3"]})
        self.plan_worker_keys_for_scans.assert_called_once_with(
            scans, keys_in_use=occupied
        )

    def test_full_scan_blocks_entire_request_before_queueing(self):
        """Return status for every scan and start none if any scan is full."""
        self.get_active_worker_state.return_value = ({"shodan": 4}, {})

        response = run(
            {"scans": ["shodan", "dnstwist"], "orgs": ["DHS"], "taskCount": 4}
        )

        self.assertEqual(response["statusCode"], 409)
        status = json.loads(response["body"])["worker_status"]
        self.assertEqual(
            status["shodan"],
            {"requested": 4, "already_active": 4, "max_workers": 4, "started": 0},
        )
        self.assertEqual(status["dnstwist"]["started"], 0)
        self.plan_worker_keys_for_scans.assert_not_called()
        self.queue_messages.assert_not_called()
        self.start_workers.assert_not_called()

    def test_tasks_only_plans_unused_keys_without_queueing(self):
        """Apply key exclusions when adding workers to an existing queue."""
        occupied = {"FLARE_API_KEYS": {"k1", "k2"}}
        self.get_active_worker_state.return_value = (
            {"flare_events": 2},
            occupied,
        )
        self.plan_worker_keys_for_scans.return_value = {"flare_events": ["k3", "k4"]}
        self.start_workers.return_value = {"flare_events": 2}

        response = run({"scans": ["flare_events"], "taskCount": 4, "tasksOnly": True})

        self.assertEqual(response["statusCode"], 200)
        scans, _, planned = self.start_workers.call_args.args
        self.assertEqual(scans[0]["count"], 2)
        self.assertEqual(planned, {"flare_events": ["k3", "k4"]})
        self.plan_worker_keys_for_scans.assert_called_once_with(
            scans, keys_in_use=occupied
        )
        self.queue_messages.assert_not_called()

    def test_invalid_launch_requests_skip_ecs_and_queue(self):
        """Reject unknown inline scans and duplicate scan entries."""
        for scans in (
            [{"scan": "not-a-scan", "count": 1}],
            ["shodan", {"scan": "shodan", "count": 1}],
        ):
            with self.subTest(scans=scans):
                response = peScanController.handler(
                    {"scans": scans, "orgs": ["DHS"]}, None
                )
                self.assertEqual(response["statusCode"], 400)

        self.get_active_worker_state.assert_not_called()
        self.queue_messages.assert_not_called()
        self.start_workers.assert_not_called()

    def test_local_and_queue_only_omit_worker_status(self):
        """Skip the ECS lookup when the request cannot launch Fargate workers."""
        for flags in ({"local": True}, {"queueOnly": True}):
            with self.subTest(flags=flags):
                response = run({"scans": ["dnstwist"], "orgs": ["DHS"], **flags})
                self.assertEqual(response["statusCode"], 200)
                self.assertNotIn("worker_status", json.loads(response["body"]))

        self.get_active_worker_state.assert_not_called()

    def test_nonpositive_worker_counts_are_rejected_before_side_effects(self):
        """Reject zero and negative counts from either launch input."""
        for count in (-1, 0):
            for payload in (
                {"scans": ["flare_ident_prune"], "taskCount": count},
                {"scans": [{"scan": "flare_ident_prune", "count": count}]},
            ):
                with self.subTest(count=count, payload=payload):
                    response = peScanController.handler(
                        {**payload, "orgs": ["DHS"]}, None
                    )
                    self.assertEqual(response["statusCode"], 400)
                    self.assertEqual(
                        json.loads(response["body"])["error"],
                        "Worker count for flare_ident_prune must be at least 1",
                    )
        self.get_active_worker_state.assert_not_called()
        self.plan_worker_keys_for_scans.assert_not_called()
        self.queue_messages.assert_not_called()
        self.start_workers.assert_not_called()


@patch.dict(
    os.environ,
    {
        "PE_FARGATE_CLUSTER_NAME": "test-cluster",
        "PE_FARGATE_TASK_DEFINITION_NAME": "test-worker:7",
    },
)
class ActiveWorkerStateTests(unittest.TestCase):
    """Verify ECS worker counts and occupied key pools."""

    @staticmethod
    def _task(status, **env):
        """Build a task with environment overrides for its main container."""
        return {
            "lastStatus": status,
            "overrides": {
                "containerOverrides": [
                    {
                        "name": "main",
                        "environment": [
                            {"name": name, "value": value}
                            for name, value in env.items()
                        ],
                    }
                ]
            },
        }

    @patch.object(peScanController.boto3, "client")
    def test_collects_active_workers_and_shared_keys(self, mock_client):
        """Include pending workers and ignore stopped workers across pages."""
        ecs = mock_client.return_value
        paginator = ecs.get_paginator.return_value
        paginator.paginate.return_value = [
            {"taskArns": ["task-1", "task-2"]},
            {"taskArns": ["task-3", "task-4"]},
        ]
        ecs.describe_tasks.side_effect = [
            {
                "tasks": [
                    self._task(
                        "RUNNING", SERVICE_TYPE="flare_events", FLARE_API_KEY="k1"
                    ),
                    self._task(
                        "PENDING", SERVICE_TYPE="flare_creds", FLARE_API_KEY="k2"
                    ),
                ]
            },
            {
                "tasks": [
                    self._task(
                        "STOPPED", SERVICE_TYPE="flare_events", FLARE_API_KEY="k3"
                    ),
                    self._task("RUNNING", PE_SHODAN_API_KEY="k4"),
                ]
            },
        ]

        counts, keys = peScanController.get_active_worker_state()

        self.assertEqual(counts, {"flare_events": 1, "flare_creds": 1})
        self.assertEqual(
            keys, {"FLARE_API_KEYS": {"k1", "k2"}, "PE_SHODAN_API_KEYS": {"k4"}}
        )
        paginator.paginate.assert_called_once_with(
            cluster="test-cluster",
            family="test-worker",
            launchType="FARGATE",
            desiredStatus="RUNNING",
        )

    @patch.object(peScanController.boto3, "client")
    def test_describe_failure_aborts_worker_lookup(self, mock_client):
        """Fail when ECS cannot verify the active worker state."""
        ecs = mock_client.return_value
        ecs.get_paginator.return_value.paginate.return_value = [
            {"taskArns": ["task-1"]}
        ]
        ecs.describe_tasks.return_value = {"failures": [{"reason": "MISSING"}]}

        with self.assertRaisesRegex(RuntimeError, "Unable to verify active"):
            peScanController.get_active_worker_state()

    @patch.dict(
        os.environ,
        {
            "IS_LOCAL": "",
            "FLARE_API_KEYS": "k1,k2,k3,k4",
            "FARGATE_SG_ID": "sg-test",
            "FARGATE_SUBNET_ID": "subnet-test",
        },
    )
    @patch.object(peScanController, "queue_messages", return_value={"flare_events": 1})
    @patch.object(peScanController, "queue_url_for_scan", return_value="test-queue")
    @patch.object(peScanController.boto3, "client")
    def test_second_flare_launch_blocked_when_first_uses_all_keys(
        self, mock_client, _mock_queue_url, mock_queue
    ):
        """Block a second scan while the first can uses entire key pool."""
        ecs = mock_client.return_value
        paginate = ecs.get_paginator.return_value.paginate
        paginate.return_value = []
        ecs.run_task.return_value = {"tasks": [{"taskArn": "test-task"}]}

        with patch.dict(
            peScanController.KEYED_SCANS["flare_events"],
            {"validate": lambda keys, max_valid=None: keys},
        ):
            first = peScanController.handler(
                {"scans": ["flare_events"], "orgs": ["DHS"], "taskCount": 4}, None
            )

        self.assertEqual(first["statusCode"], 200)
        self.assertEqual(json.loads(first["body"])["started"], {"flare_events": 4})

        overrides = [call.kwargs["overrides"] for call in ecs.run_task.call_args_list]
        assigned_keys = [
            item["value"]
            for override in overrides
            for item in override["containerOverrides"][0]["environment"]
            if item["name"] == "FLARE_API_KEY"
        ]
        self.assertEqual(assigned_keys, ["k1", "k2", "k3", "k4"])

        paginate.return_value = [{"taskArns": ["task1", "task2", "task3", "task4"]}]
        ecs.describe_tasks.return_value = {
            "tasks": [
                {"lastStatus": "RUNNING", "overrides": override}
                for override in overrides
            ]
        }
        ecs.run_task.reset_mock()
        mock_queue.reset_mock()

        second = peScanController.handler(
            {"scans": ["flare_creds"], "orgs": ["DHS"], "taskCount": 4}, None
        )

        self.assertEqual(second["statusCode"], 400)
        self.assertIn("No unused API keys available for flare_creds", second["body"])
        mock_queue.assert_not_called()
        ecs.run_task.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class FargateTaskBatchingTests(unittest.TestCase):
    """Verify Fargate task batching respects the 10-task-per-call API limit."""

    @patch.dict(
        os.environ,
        {
            "PE_FARGATE_CLUSTER_NAME": "test-cluster",
            "PE_FARGATE_TASK_DEFINITION_NAME": "test-task",
            "FARGATE_SG_ID": "sg-test",
            "FARGATE_SUBNET_ID": "subnet-test",
        },
    )
    @patch.object(peScanController, "queue_url_for_scan", return_value="test-queue")
    @patch.object(peScanController.boto3, "client")
    def test_count_10_makes_single_call(self, mock_client, _mock_queue_url):
        """A request for exactly 10 tasks should make one run_task call."""
        run_task = mock_client.return_value.run_task
        run_task.return_value = {
            "tasks": [{"taskArn": f"arn:aws:ecs:task:{i}"} for i in range(10)]
        }

        peScanController.start_fargate_tasks([{"scan": "dnstwist", "count": 10}])

        self.assertEqual(run_task.call_count, 1)
        self.assertEqual(run_task.call_args.kwargs["count"], 10)

    @patch.dict(
        os.environ,
        {
            "PE_FARGATE_CLUSTER_NAME": "test-cluster",
            "PE_FARGATE_TASK_DEFINITION_NAME": "test-task",
            "FARGATE_SG_ID": "sg-test",
            "FARGATE_SUBNET_ID": "subnet-test",
        },
    )
    @patch.object(peScanController, "queue_url_for_scan", return_value="test-queue")
    @patch.object(peScanController.boto3, "client")
    def test_count_11_makes_two_calls(self, mock_client, _mock_queue_url):
        """A request for 11 tasks should make two calls: 10 + 1."""
        run_task = mock_client.return_value.run_task

        def side_effect(*args, **kwargs):
            count = kwargs.get("count", 1)
            return {
                "tasks": [{"taskArn": f"arn:aws:ecs:task:{i}"} for i in range(count)]
            }

        run_task.side_effect = side_effect

        peScanController.start_fargate_tasks([{"scan": "dnstwist", "count": 11}])

        self.assertEqual(run_task.call_count, 2)
        self.assertEqual(run_task.call_args_list[0].kwargs["count"], 10)
        self.assertEqual(run_task.call_args_list[1].kwargs["count"], 1)

    @patch.dict(
        os.environ,
        {
            "PE_FARGATE_CLUSTER_NAME": "test-cluster",
            "PE_FARGATE_TASK_DEFINITION_NAME": "test-task",
            "FARGATE_SG_ID": "sg-test",
            "FARGATE_SUBNET_ID": "subnet-test",
        },
    )
    @patch.object(peScanController, "queue_url_for_scan", return_value="test-queue")
    @patch.object(peScanController.boto3, "client")
    def test_count_25_makes_three_calls(self, mock_client, _mock_queue_url):
        """A request for 25 tasks should make three calls: 10 + 10 + 5."""
        run_task = mock_client.return_value.run_task

        def side_effect(*args, **kwargs):
            count = kwargs.get("count", 1)
            return {
                "tasks": [{"taskArn": f"arn:aws:ecs:task:{i}"} for i in range(count)]
            }

        run_task.side_effect = side_effect

        peScanController.start_fargate_tasks([{"scan": "dnstwist", "count": 25}])

        self.assertEqual(run_task.call_count, 3)
        self.assertEqual(run_task.call_args_list[0].kwargs["count"], 10)
        self.assertEqual(run_task.call_args_list[1].kwargs["count"], 10)
        self.assertEqual(run_task.call_args_list[2].kwargs["count"], 5)

    @patch.dict(
        os.environ,
        {
            "PE_FARGATE_CLUSTER_NAME": "test-cluster",
            "PE_FARGATE_TASK_DEFINITION_NAME": "test-task",
            "FARGATE_SG_ID": "sg-test",
            "FARGATE_SUBNET_ID": "subnet-test",
        },
    )
    @patch.object(peScanController, "queue_url_for_scan", return_value="test-queue")
    @patch.object(peScanController.boto3, "client")
    def test_partial_failure_includes_started_arns(self, mock_client, _mock_queue_url):
        """When a later batch fails, the error should include ARNs from earlier batches."""
        run_task = mock_client.return_value.run_task

        call_count = [0]

        def side_effect(*args, **kwargs):
            call_count[0] += 1
            count = kwargs.get("count", 1)
            if call_count[0] == 1:
                return {
                    "tasks": [
                        {"taskArn": f"arn:aws:ecs:task:batch1-{i}"}
                        for i in range(count)
                    ]
                }
            return {
                "failures": [{"arn": "test", "reason": "RESOURCE:CE:CAPACITY"}],
            }

        run_task.side_effect = side_effect

        with self.assertRaises(RuntimeError) as ctx:
            peScanController.start_fargate_tasks([{"scan": "dnstwist", "count": 12}])

        error_msg = str(ctx.exception)
        self.assertIn("arn:aws:ecs:task:batch1-0", error_msg)
        self.assertIn("arn:aws:ecs:task:batch1-9", error_msg)

    @patch.dict(
        os.environ,
        {
            "PE_FARGATE_CLUSTER_NAME": "test-cluster",
            "PE_FARGATE_TASK_DEFINITION_NAME": "test-task",
            "FARGATE_SG_ID": "sg-test",
            "FARGATE_SUBNET_ID": "subnet-test",
        },
    )
    @patch.object(peScanController, "queue_url_for_scan", return_value="test-queue")
    @patch.object(peScanController.boto3, "client")
    @patch("time.sleep")
    def test_throttling_retry_with_backoff(
        self, mock_sleep, mock_client, _mock_queue_url
    ):
        """Transient throttling errors should be retried with exponential backoff."""
        run_task = mock_client.return_value.run_task

        throttle_error = ClientError(
            {"Error": {"Code": "Throttling", "Message": "Rate exceeded"}},
            "RunTask",
        )

        call_count = [0]

        def side_effect(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] <= 2:
                raise throttle_error
            return {
                "tasks": [
                    {"taskArn": f"arn:aws:ecs:task:{i}"}
                    for i in range(kwargs.get("count", 1))
                ]
            }

        run_task.side_effect = side_effect

        peScanController.start_fargate_tasks([{"scan": "dnstwist", "count": 1}])

        self.assertEqual(run_task.call_count, 3)
        # Verify exponential backoff: 2s, 4s
        self.assertEqual(mock_sleep.call_args_list[0].args[0], 2)
        self.assertEqual(mock_sleep.call_args_list[1].args[0], 4)

    @patch.dict(
        os.environ,
        {
            "PE_FARGATE_CLUSTER_NAME": "test-cluster",
            "PE_FARGATE_TASK_DEFINITION_NAME": "test-task",
            "FARGATE_SG_ID": "sg-test",
            "FARGATE_SUBNET_ID": "subnet-test",
        },
    )
    @patch.object(peScanController, "queue_url_for_scan", return_value="test-queue")
    @patch.object(peScanController.boto3, "client")
    def test_non_retryable_error_fails_immediately(self, mock_client, _mock_queue_url):
        """Non-retryable errors should not be retried."""
        run_task = mock_client.return_value.run_task

        non_retryable_error = ClientError(
            {"Error": {"Code": "InvalidParameterException", "Message": "Bad param"}},
            "RunTask",
        )
        run_task.side_effect = non_retryable_error

        with self.assertRaises(RuntimeError) as ctx:
            peScanController.start_fargate_tasks([{"scan": "dnstwist", "count": 1}])

        # Should fail on first attempt, no retries
        self.assertEqual(run_task.call_count, 1)
        self.assertIn("InvalidParameterException", str(ctx.exception))

    @patch.dict(
        os.environ,
        {
            "PE_FARGATE_CLUSTER_NAME": "test-cluster",
            "PE_FARGATE_TASK_DEFINITION_NAME": "test-task",
            "FARGATE_SG_ID": "sg-test",
            "FARGATE_SUBNET_ID": "subnet-test",
        },
    )
    @patch.object(peScanController, "queue_url_for_scan", return_value="test-queue")
    @patch.object(peScanController.boto3, "client")
    def test_ecs_returns_fewer_tasks_than_requested_logs_warning(
        self, mock_client, _mock_queue_url
    ):
        """When ECS returns fewer tasks than requested, a warning should be logged."""
        run_task = mock_client.return_value.run_task
        run_task.return_value = {"tasks": [{"taskArn": "arn:aws:ecs:task:only-one"}]}

        with self.assertLogs(peScanController.LOGGER, level="WARNING") as logs:
            peScanController.start_fargate_tasks([{"scan": "dnstwist", "count": 10}])

        warning_output = "\n".join(logs.output)
        self.assertIn("returned 1 task(s)", warning_output)
        self.assertIn("but 10 were requested", warning_output)
