"""Tests for keyed-scan worker planning."""

# Standard Python Libraries
import os
import unittest
from unittest.mock import Mock, patch

# Third-Party Libraries
from pe.worker_key_planner import (
    KEYED_SCANS,
    ShodanRateLimitError,
    _check_shodan_api_key,
    _validate_shodan,
    api_key_label,
    plan_worker_keys,
    plan_worker_keys_for_scans,
    worker_key_env,
)


class ApiKeyLabelTests(unittest.TestCase):
    """Verify masked API key labels for logs."""

    def test_masks_long_keys(self):
        """Long keys should log only the last four characters."""
        self.assertEqual(api_key_label("abcdefghijklmnop"), "...mnop")

    def test_short_keys_are_fully_masked(self):
        """Short keys should not be logged verbatim."""
        self.assertEqual(api_key_label("abc"), "****")


class PlanWorkerKeysTests(unittest.TestCase):
    """Verify load / validate / clamp for keyed scans."""

    @patch.dict(
        "pe.worker_key_planner.KEYED_SCANS",
        {
            "flare_creds": {
                "keys_env": "FLARE_API_KEYS",
                "worker_env": "FLARE_API_KEY",
                "validate": lambda keys, max_valid=None: keys,
            },
            "flare_events": {
                "keys_env": "FLARE_API_KEYS",
                "worker_env": "FLARE_API_KEY",
                "validate": lambda keys, max_valid=None: keys,
            },
            "shodan": {
                "keys_env": "PE_SHODAN_API_KEYS",
                "worker_env": "PE_SHODAN_API_KEY",
                "validate": lambda keys, max_valid=None: keys,
            },
        },
        clear=False,
    )
    def test_count_higher_than_keys_caps(self):
        """Requested count above valid keys starts one container per key."""
        with patch.dict(os.environ, {"FLARE_API_KEYS": "k1,k2"}, clear=False):
            self.assertEqual(plan_worker_keys("flare_creds", 5), ["k1", "k2"])
            self.assertEqual(plan_worker_keys("flare_events", 5), ["k1", "k2"])
        with patch.dict(os.environ, {"PE_SHODAN_API_KEYS": "k1,k2"}, clear=False):
            self.assertEqual(plan_worker_keys("shodan", 5), ["k1", "k2"])

    @patch.dict(
        "pe.worker_key_planner.KEYED_SCANS",
        {
            "shodan": {
                "keys_env": "PE_SHODAN_API_KEYS",
                "worker_env": "PE_SHODAN_API_KEY",
                "validate": lambda keys, max_valid=None: keys,
            }
        },
        clear=False,
    )
    def test_count_lower_than_keys_uses_requested(self):
        """Requested count below valid keys uses only that many."""
        with patch.dict(os.environ, {"PE_SHODAN_API_KEYS": "k1,k2,k3"}, clear=False):
            self.assertEqual(plan_worker_keys("shodan", 2), ["k1", "k2"])

    @patch.dict(
        "pe.worker_key_planner.KEYED_SCANS",
        {
            "flare_creds": {
                "keys_env": "FLARE_API_KEYS",
                "worker_env": "FLARE_API_KEY",
                "validate": lambda keys, max_valid=None: [],
            },
            "flare_events": {
                "keys_env": "FLARE_API_KEYS",
                "worker_env": "FLARE_API_KEY",
                "validate": lambda keys, max_valid=None: [],
            },
            "shodan": {
                "keys_env": "PE_SHODAN_API_KEYS",
                "worker_env": "PE_SHODAN_API_KEY",
                "validate": lambda keys, max_valid=None: [],
            },
        },
        clear=False,
    )
    def test_no_valid_keys_raises(self):
        """Zero valid keys should raise ValueError."""
        with patch.dict(os.environ, {"FLARE_API_KEYS": "bad"}, clear=False):
            with self.assertRaises(ValueError):
                plan_worker_keys("flare_creds", 1)
                plan_worker_keys("flare_events", 1)
        with patch.dict(os.environ, {"PE_SHODAN_API_KEYS": "bad"}, clear=False):
            with self.assertRaises(ValueError):
                plan_worker_keys("shodan", 1)

    @patch.dict(
        "pe.worker_key_planner.KEYED_SCANS",
        {
            "flare_creds": {
                "keys_env": "FLARE_API_KEYS",
                "worker_env": "FLARE_API_KEY",
                "validate": lambda keys, max_valid=None: keys[:3],
            },
            "flare_events": {
                "keys_env": "FLARE_API_KEYS",
                "worker_env": "FLARE_API_KEY",
                "validate": lambda keys, max_valid=None: keys[:3],
            },
            "shodan": {
                "keys_env": "PE_SHODAN_API_KEYS",
                "worker_env": "PE_SHODAN_API_KEY",
                "validate": lambda keys, max_valid=None: keys[:3],
            },
        },
        clear=False,
    )
    def test_empty_env_raises(self):
        """Empty keys env var should raise before validation."""
        with patch.dict(os.environ, {"FLARE_API_KEYS": ""}, clear=False):
            with self.assertRaises(ValueError):
                plan_worker_keys("flare_creds", 2)
        with patch.dict(os.environ, {"FLARE_API_KEYS": ""}, clear=False):
            with self.assertRaises(ValueError):
                plan_worker_keys("flare_events", 2)
        with patch.dict(os.environ, {"PE_SHODAN_API_KEYS": ""}, clear=False):
            with self.assertRaises(ValueError):
                plan_worker_keys("shodan", 2)
        with patch.dict(os.environ, {"PE_SHODAN_API_KEYS": ""}, clear=False):
            with self.assertRaises(ValueError):
                plan_worker_keys("shodan", 2)


class WorkerKeyEnvTests(unittest.TestCase):
    """Verify per-worker env injection."""

    def test_flare_includes_tenant(self):
        """Flare workers get FLARE_API_KEY and FLARE_TENANT_ID."""
        with patch.dict(os.environ, {"FLARE_TENANT_ID": "123"}, clear=False):
            env = worker_key_env("flare_events", "secret")
        self.assertEqual(env["FLARE_API_KEY"], "secret")
        self.assertEqual(env["FLARE_TENANT_ID"], "123")

    def test_shodan_singular_key(self):
        """Shodan workers get PE_SHODAN_API_KEY only."""
        env = worker_key_env("shodan", "secret")
        self.assertEqual(env, {"PE_SHODAN_API_KEY": "secret"})


class ShodanValidationTests(unittest.TestCase):
    """Verify Shodan key validation and rate-limit retries."""

    @patch("pe.worker_key_planner._check_shodan_api_key")
    def test_validate_shodan_stops_at_max_valid(self, mock_check):
        """Validation should stop once max_valid keys are found."""
        mock_check.return_value = None
        keys = ["k1", "k2", "k3", "k4"]

        result = _validate_shodan(keys, max_valid=2)

        self.assertEqual(result, ["k1", "k2"])
        self.assertEqual(mock_check.call_count, 2)

    @patch("shodan.Shodan")
    def test_check_shodan_api_key_retries_on_rate_limit(self, mock_shodan):
        """Rate-limit errors should be retried before failing."""
        client = mock_shodan.return_value
        client.info.side_effect = [
            Exception("Rate limit reached"),
            Exception("Rate limit reached"),
            None,
        ]

        _check_shodan_api_key("secret-key")

        self.assertEqual(client.info.call_count, 3)

    @patch("shodan.Shodan")
    def test_check_shodan_api_key_raises_after_retries_exhausted(self, mock_shodan):
        """Rate-limit errors should fail after max retries."""
        client = mock_shodan.return_value
        client.info.side_effect = Exception("Rate limit reached")

        with self.assertRaises(ShodanRateLimitError):
            _check_shodan_api_key("secret-key")

        self.assertEqual(client.info.call_count, 4)

    @patch("shodan.Shodan")
    def test_check_shodan_api_key_does_not_retry_other_errors(self, mock_shodan):
        """Non-rate-limit errors should fail immediately."""
        client = mock_shodan.return_value
        client.info.side_effect = Exception("Invalid API key")

        with self.assertRaises(Exception) as ctx:
            _check_shodan_api_key("bad-key")

        self.assertNotIsInstance(ctx.exception, ShodanRateLimitError)
        client.info.assert_called_once()


class RegistryTests(unittest.TestCase):
    """Verify keyed scan registry."""

    def test_flare_and_shodan_registered(self):
        """Flare and Shodan scans should be in KEYED_SCANS."""
        self.assertIn("flare_creds", KEYED_SCANS)
        self.assertIn("flare_events", KEYED_SCANS)

    def test_shodan_scans_registered(self):
        """Shodan scans should be in KEYED_SCANS."""
        self.assertIn("shodan", KEYED_SCANS)
        self.assertIn("asmsync", KEYED_SCANS)
        self.assertIn("shodan_top_cves", KEYED_SCANS)


class UnusedWorkerKeysTests(unittest.TestCase):
    """Verify key exclusions and assignments across shared pools."""

    @patch.dict(os.environ, {"PE_SHODAN_API_KEYS": "k1,k2,k3,k3,k4"})
    def test_filters_occupied_and_duplicate_keys_before_validation(self):
        """Validate each remaining key once, in configured order."""
        validate = Mock(return_value=["k3", "k4"])
        with patch.dict(KEYED_SCANS["shodan"], {"validate": validate}):
            keys = plan_worker_keys("shodan", 2, excluded_keys={"k1", "k2"})

        self.assertEqual(keys, ["k3", "k4"])
        validate.assert_called_once_with(["k3", "k4"], max_valid=2)

    @patch.dict(os.environ, {"FLARE_API_KEYS": "k1,k2"})
    def test_all_occupied_keys_raise_before_validation(self):
        """Reject the launch when every configured key is occupied."""
        validate = Mock()
        with patch.dict(KEYED_SCANS["flare_events"], {"validate": validate}):
            with self.assertRaisesRegex(ValueError, "No unused API keys"):
                plan_worker_keys("flare_events", 1, excluded_keys={"k1", "k2"})

        validate.assert_not_called()

    @patch.dict(
        os.environ,
        {"FLARE_API_KEYS": "k1,k2,k3", "PE_SHODAN_API_KEYS": "k1,k2"},
    )
    def test_allocates_once_per_shared_pool(self):
        """Reserve each planned key within its pool for the rest of the request."""
        scans = [
            {"scan": "flare_events", "count": 1},
            {"scan": "flare_creds", "count": 1},
            {"scan": "shodan", "count": 1},
            {"scan": "dnstwist", "count": 1},
        ]
        occupied = {"FLARE_API_KEYS": {"k1"}}

        def validate(keys, max_valid=None):
            return keys[:max_valid]

        with (
            patch.dict(KEYED_SCANS["flare_events"], {"validate": validate}),
            patch.dict(KEYED_SCANS["flare_creds"], {"validate": validate}),
            patch.dict(KEYED_SCANS["shodan"], {"validate": validate}),
        ):
            planned = plan_worker_keys_for_scans(scans, keys_in_use=occupied)

        self.assertEqual(
            planned,
            {"flare_events": ["k2"], "flare_creds": ["k3"], "shodan": ["k1"]},
        )
        self.assertEqual(occupied, {"FLARE_API_KEYS": {"k1"}})

    @patch.dict(os.environ, {"FLARE_API_KEYS": "k1,k2,k3,k4"})
    def test_shared_pool_exhaustion_rejects_multi_scan_plan(self):
        """Reject the plan when the first scan's allocation exhaust the API key pool."""
        validate = Mock(return_value=["k1", "k2", "k3", "k4"])
        second_validate = Mock()
        scans = [
            {"scan": "flare_events", "count": 4},
            {"scan": "flare_creds", "count": 1},
        ]
        with (
            patch.dict(KEYED_SCANS["flare_events"], {"validate": validate}),
            patch.dict(KEYED_SCANS["flare_creds"], {"validate": second_validate}),
        ):
            with self.assertRaisesRegex(ValueError, "No unused API keys.*flare_creds"):
                plan_worker_keys_for_scans(scans, keys_in_use={})
        validate.assert_called_once_with(["k1", "k2", "k3", "k4"], max_valid=4)
        second_validate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
