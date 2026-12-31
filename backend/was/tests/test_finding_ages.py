"""Tests for Qualys maximum finding-age retrieval."""

# Standard Python Libraries
from datetime import datetime, timezone
import unittest
from unittest.mock import Mock

# Third-Party Libraries
# First-Party Libraries
from was_reports.qualys import finding_ages

CURRENT_TIME = datetime(2026, 8, 27, 13, 0, tzinfo=timezone.utc)


def finding_response(first_detected: str) -> str:
    """Return a minimal Qualys finding response."""
    return """<ServiceResponse><data><Finding><firstDetectedDate>{}</firstDetectedDate>
</Finding></data></ServiceResponse>""".format(
        first_detected
    )


class FindingAgeTests(unittest.TestCase):
    """Validate critical and urgent Qualys finding-age behavior."""

    def test_payload_preserves_legacy_filters(self) -> None:
        """Filter by tag, active statuses, severity, and false-positive state."""
        payload = finding_ages.build_oldest_finding_payload("CUSTOMER", "4")

        self.assertIn("CUSTOMER", payload)
        self.assertIn("ACTIVE, NEW, REOPENED", payload)
        self.assertIn('field="severity"', payload)
        self.assertIn(">4<", payload)
        self.assertIn("FALSE_POSITIVE", payload)
        self.assertIn("<limitResults>1</limitResults>", payload)

    def test_retrieve_finding_ages_returns_all_severity_levels(self) -> None:
        """Calculate ages for all five severity levels from separate Qualys responses."""
        client = Mock()
        client.request.side_effect = [
            finding_response("2026-08-10T13:00:00Z"),  # Minimal (1)
            finding_response("2026-08-15T13:00:00Z"),  # Medium (2)
            finding_response("2026-08-20T13:00:00Z"),  # Serious (3)
            finding_response("2026-08-17T13:00:00Z"),  # Critical (4)
            finding_response("2026-08-07T13:00:00Z"),  # Urgent (5)
        ]

        result = finding_ages.retrieve_finding_ages(
            client,
            "CUSTOMER",
            CURRENT_TIME,
        )

        self.assertEqual(result.minimal_days, 17)
        self.assertEqual(result.medium_days, 12)
        self.assertEqual(result.serious_days, 7)
        self.assertEqual(result.critical_days, 10)
        self.assertEqual(result.urgent_days, 20)
        self.assertEqual(client.request.call_count, 5)

    def test_missing_severity_returns_zero_without_hiding_others(self) -> None:
        """Keep available ages when any severity has no findings."""
        client = Mock()
        client.request.side_effect = [
            "<ServiceResponse><data /></ServiceResponse>",  # Minimal (1) = 0
            finding_response("2026-08-15T13:00:00Z"),  # Medium (2)
            "<ServiceResponse><data /></ServiceResponse>",  # Serious (3) = 0
            finding_response("2026-08-17T13:00:00Z"),  # Critical (4)
            finding_response("2026-08-07T13:00:00Z"),  # Urgent (5)
        ]

        result = finding_ages.retrieve_finding_ages(
            client,
            "CUSTOMER",
            CURRENT_TIME,
        )

        self.assertEqual(result.minimal_days, 0)
        self.assertEqual(result.medium_days, 12)
        self.assertEqual(result.serious_days, 0)
        self.assertEqual(result.critical_days, 10)
        self.assertEqual(result.urgent_days, 20)

    def test_minimal_severity_builds_correct_payload(self) -> None:
        """Filter payload correctly for Minimal severity (level 1)."""
        payload = finding_ages.build_oldest_finding_payload("STAKEHOLDER", "1")
        self.assertIn(">1<", payload)
        self.assertIn("STAKEHOLDER", payload)

    def test_medium_severity_builds_correct_payload(self) -> None:
        """Filter payload correctly for Medium severity (level 2)."""
        payload = finding_ages.build_oldest_finding_payload("STAKEHOLDER", "2")
        self.assertIn(">2<", payload)
        self.assertIn("STAKEHOLDER", payload)

    def test_serious_severity_builds_correct_payload(self) -> None:
        """Filter payload correctly for Serious severity (level 3)."""
        payload = finding_ages.build_oldest_finding_payload("STAKEHOLDER", "3")
        self.assertIn(">3<", payload)
        self.assertIn("STAKEHOLDER", payload)

    def test_parse_rejects_doctype_and_external_entity(self) -> None:
        """Reject malicious response XML before resolving an external entity."""
        response = (
            '<!DOCTYPE ServiceResponse [<!ENTITY secret SYSTEM "file:///etc/passwd">]>'
            "<ServiceResponse><data><Finding><firstDetectedDate>"
            "&secret;</firstDetectedDate></Finding></data></ServiceResponse>"
        )

        with self.assertRaisesRegex(
            ValueError, "Qualys returned unsafe or invalid finding XML."
        ):
            finding_ages.parse_first_detected(response)


if __name__ == "__main__":
    unittest.main()
