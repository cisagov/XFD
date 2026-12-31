"""Tests for peAdHocMailerController input validation."""

# Standard Python Libraries
import json
import unittest

# Third-Party Libraries
from pe.peAdHocMailerController import _resolve_orgs_arg, run


class ResolveOrgsArgTests(unittest.TestCase):
    """_resolve_orgs_arg rejects ambiguous/empty inputs and returns a clean CSV."""

    def test_string_all(self):
        """'all' passes through unchanged."""
        self.assertEqual(_resolve_orgs_arg("all"), "all")

    def test_string_csv(self):
        """A comma-separated string passes through unchanged."""
        self.assertEqual(_resolve_orgs_arg("DHS,DOC"), "DHS,DOC")

    def test_string_whitespace_stripped(self):
        """Leading/trailing whitespace is stripped from a string value."""
        self.assertEqual(_resolve_orgs_arg("  DHS  "), "DHS")

    def test_list_valid(self):
        """A list of org names is joined into a comma-separated string."""
        self.assertEqual(_resolve_orgs_arg(["DHS", "DOC"]), "DHS,DOC")

    def test_list_all(self):
        """['all'] resolves to the string 'all'."""
        self.assertEqual(_resolve_orgs_arg(["all"]), "all")

    def test_empty_string_raises(self):
        """An empty string raises ValueError."""
        with self.assertRaises(ValueError):
            _resolve_orgs_arg("")

    def test_whitespace_string_raises(self):
        """A whitespace-only string raises ValueError."""
        with self.assertRaises(ValueError):
            _resolve_orgs_arg("   ")

    def test_empty_list_raises(self):
        """An empty list raises ValueError."""
        with self.assertRaises(ValueError):
            _resolve_orgs_arg([])

    def test_list_of_empty_strings_raises(self):
        """[""] must not silently resolve to '' and then default to 'all' in the shell."""
        with self.assertRaises(ValueError):
            _resolve_orgs_arg([""])

    def test_list_of_whitespace_strings_raises(self):
        """A list of whitespace-only strings raises ValueError."""
        with self.assertRaises(ValueError):
            _resolve_orgs_arg(["  ", " "])

    def test_list_non_string_items_raises(self):
        """A list containing non-string items raises ValueError."""
        with self.assertRaises(ValueError):
            _resolve_orgs_arg([None, "DHS"])

    def test_non_string_non_list_raises(self):
        """A boolean raises ValueError."""
        with self.assertRaises(ValueError):
            _resolve_orgs_arg(False)

    def test_integer_raises(self):
        """An integer raises ValueError."""
        with self.assertRaises(ValueError):
            _resolve_orgs_arg(123)


class RunOrgsValidationTests(unittest.TestCase):
    """run() rejects bad orgs values before attempting to start any task."""

    def _run(self, orgs):
        """Invoke run() with a minimal valid jobId and the given orgs value."""
        return run({"jobId": "test-job-2026", "orgs": orgs})

    def test_null_orgs_returns_400(self):
        """Null orgs returns 400."""
        resp = self._run(None)
        self.assertEqual(resp["statusCode"], 400)

    def test_false_orgs_returns_400(self):
        """False orgs returns 400."""
        resp = self._run(False)
        self.assertEqual(resp["statusCode"], 400)

    def test_empty_string_orgs_returns_400(self):
        """An empty string for orgs returns 400."""
        resp = self._run("")
        self.assertEqual(resp["statusCode"], 400)

    def test_empty_list_orgs_returns_400(self):
        """An empty list for orgs returns 400."""
        resp = self._run([])
        self.assertEqual(resp["statusCode"], 400)

    def test_list_of_empty_strings_returns_400(self):
        """[""] must be rejected — not silently defaulted to 'all'."""
        resp = self._run([""])
        self.assertEqual(resp["statusCode"], 400)
        body = json.loads(resp["body"])
        self.assertIn("orgs", body.get("error", ""))

    def test_non_string_non_list_returns_400(self):
        """An integer for orgs returns 400."""
        resp = self._run(123)
        self.assertEqual(resp["statusCode"], 400)

    def test_dict_orgs_returns_400(self):
        """A dict for orgs returns 400."""
        resp = self._run({"key": "val"})
        self.assertEqual(resp["statusCode"], 400)


if __name__ == "__main__":
    unittest.main()
