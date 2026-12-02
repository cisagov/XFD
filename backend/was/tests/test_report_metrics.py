"""Tests for WAS summary and chart metric calculations."""

# Standard Python Libraries
from datetime import datetime, timezone
from pathlib import Path
import unittest

# Third-Party Libraries
# First-Party Libraries
from was_reports.reporting import report_metrics

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "was_report_metrics.xml"
CURRENT_TIME = datetime(2026, 8, 27, 13, 0)
EXPECTED_OWASP_2025_LABELS = {
    "A1": "Broken Access Control",
    "A2": "Security Misconfiguration",
    "A3": "Software Supply Chain Failures",
    "A4": "Cryptographic Failures",
    "A5": "Injection",
    "A6": "Insecure Design",
    "A7": "Authentication Failures",
    "A8": "Software or Data Integrity Failures",
    "A9": "Security Logging and Alerting Failures",
    "A10": "Mishandling of Exceptional Conditions",
}


class ReportMetricsTests(unittest.TestCase):
    """Validate legacy-compatible report metric calculations."""

    def test_owasp_labels_match_qualys_2025_categories(self) -> None:
        """Map each Qualys A-code to its exact OWASP 2025 graph label."""
        self.assertEqual(
            report_metrics.OWASP_LABELS,
            EXPECTED_OWASP_2025_LABELS,
        )

    def test_calculate_summary_metrics_preserves_template_values(self) -> None:
        """Extract global summary values and legacy colors."""
        metrics = report_metrics.calculate_summary_metrics(FIXTURE_PATH.read_bytes())

        self.assertEqual(metrics.start_date, "26 Aug 2026")
        self.assertEqual(metrics.security_risk, "High")
        self.assertEqual(metrics.total_information_findings, "7")
        self.assertEqual(metrics.web_application_count, "2")
        self.assertEqual(metrics.sensitive_content_count, "1")
        self.assertEqual(metrics.risk_color, "CB0000")
        self.assertEqual(metrics.sensitive_color, "c41230")

    def test_report_card_preserves_risk_labels_and_supplies_hex_colors(self) -> None:
        """Keep the Qualys label and give XeLaTeX a valid color for each risk."""
        report = FIXTURE_PATH.read_text()
        for label, color in (
            ("High", "CB0000"),
            ("Medium", "FFC702"),
            ("Low", "32CB00"),
            ("None", "595959"),
            ("Unrecognized", "595959"),
        ):
            with self.subTest(label=label):
                metrics = report_metrics.calculate_summary_metrics(
                    report.replace("<SECURITY_RISK>High", f"<SECURITY_RISK>{label}")
                )
                self.assertEqual(metrics.security_risk, label)
                self.assertEqual(metrics.risk_color, color)

    def test_severity_totals_count_open_findings_instead_of_summary_rows(self) -> None:
        """Exclude fixed findings and ignore conflicting Qualys summary rows."""
        totals = report_metrics.calculate_severity_totals(FIXTURE_PATH.read_bytes())

        self.assertEqual(totals, ("0", "2", "0", "0", "1"))

    def test_open_finding_severity_must_be_between_one_and_five(self) -> None:
        """Reject invalid levels before they can disappear from the histogram."""
        report = FIXTURE_PATH.read_text()
        for value in ("0", "6", "High"):
            with self.subTest(value=value), self.assertRaisesRegex(
                ValueError, "invalid severity"
            ):
                report_metrics.calculate_severity_totals(
                    report.replace(
                        "<SEVERITY>5</SEVERITY>", f"<SEVERITY>{value}</SEVERITY>"
                    )
                )

    def test_flat_severity_rows_require_verified_ownership(self) -> None:
        """Prevent callers without a Qualys client from emitting misleading zero rows."""
        report = "<RESULTS><VULNERABILITY_LIST><VULNERABILITY/></VULNERABILITY_LIST></RESULTS>"
        with self.assertRaisesRegex(ValueError, "verified application ownership"):
            report_metrics.calculate_severity_totals(
                f"<WAS_WEBAPP_REPORT>{report}</WAS_WEBAPP_REPORT>"
            )

    def test_calculate_finding_metrics_preserves_status_counts(self) -> None:
        """Count fixed, total, new, reopened, and active findings."""
        metrics = report_metrics.calculate_finding_metrics(
            FIXTURE_PATH.read_bytes(),
            CURRENT_TIME,
        )

        self.assertEqual(metrics.fixed_count, 1)
        self.assertEqual(metrics.total_count, 4)
        self.assertEqual(metrics.new_count, 1)
        self.assertEqual(metrics.reopened_count, 1)
        self.assertEqual(metrics.active_count, 1)
        self.assertEqual(report_metrics.fixed_percentage(1, 4), 25)

    def test_calculate_finding_metrics_maps_groups_and_owasp(self) -> None:
        """Map active QIDs to group and OWASP 2025 labels."""
        metrics = report_metrics.calculate_finding_metrics(
            FIXTURE_PATH.read_bytes(),
            CURRENT_TIME,
        )

        self.assertEqual(metrics.group_counts["Path Disclosure"], 1)
        self.assertEqual(metrics.group_counts["Information Disclosure"], 1)
        self.assertEqual(metrics.group_counts["SQL Injection"], 1)
        self.assertEqual(metrics.group_counts["Cross-Site Scripting"], 0)
        self.assertEqual(metrics.owasp_counts["Broken Access Control"], 1)
        self.assertEqual(
            metrics.owasp_counts["Software Supply Chain Failures"],
            2,
        )
        self.assertEqual(
            metrics.owasp_counts["Authentication Failures"],
            0,
        )

    def test_display_values_and_unknown_categories_in_grouped_report(self) -> None:
        """Count display labels independently and avoid relabeling older OWASP editions."""
        report = FIXTURE_PATH.read_text().replace(">PATH<", ">Path Disclosure<")
        report = report.replace(">A1<", ">A01:2025 Broken Access Control<")
        report = report.replace(">INFO<", ">Unlisted group<")
        report = report.replace(">A3<", ">A03<", 1)
        report = report.replace(">A3<", ">A03:2021 Injection<")
        metrics = report_metrics.calculate_finding_metrics(report, CURRENT_TIME)

        self.assertEqual(metrics.group_counts["Path Disclosure"], 1)
        self.assertEqual(metrics.group_counts["SQL Injection"], 1)
        self.assertEqual(sum(metrics.group_counts.values()), 2)
        self.assertEqual(metrics.owasp_counts["Broken Access Control"], 1)
        self.assertEqual(metrics.owasp_counts["Software Supply Chain Failures"], 1)
        self.assertEqual(sum(metrics.owasp_counts.values()), 2)

    def test_calculate_finding_metrics_preserves_cumulative_months(self) -> None:
        """Count findings cumulatively using legacy monthly comparisons."""
        metrics = report_metrics.calculate_finding_metrics(
            FIXTURE_PATH.read_bytes(),
            CURRENT_TIME,
        )

        self.assertEqual(metrics.fixed_monthly["August 2026"], 1)
        self.assertEqual(metrics.fixed_monthly["July 2026"], 0)
        self.assertEqual(metrics.vulnerabilities_monthly["August 2026"], 3)
        self.assertEqual(metrics.vulnerabilities_monthly["July 2026"], 2)
        self.assertEqual(metrics.vulnerabilities_monthly["June 2026"], 1)
        self.assertEqual(metrics.vulnerabilities_monthly["May 2026"], 0)

    def test_monthly_counts_compare_offset_at_utc_cutoff(self) -> None:
        """Include a detection at the July cutoff and exclude one minute later."""
        cutoff = datetime(2026, 8, 1, tzinfo=timezone.utc)
        counts = report_metrics.initialize_monthly_counts(cutoff)
        for value in ("30 Jun 2026 06:00PM CST-0600", "01 Jul 2026 12:01AM UTC"):
            report_metrics.increment_monthly_counts(counts, value, cutoff)

        self.assertEqual(counts["July 2026"], 1)
        self.assertEqual(counts["August 2026"], 2)

    def test_fixed_percentage_handles_empty_report(self) -> None:
        """Return zero when the report contains no findings."""
        self.assertEqual(report_metrics.fixed_percentage(0, 0), 0)

    def test_finding_metrics_accept_timezone_aware_current_time(self) -> None:
        """Compare Qualys UTC timestamps with the service UTC clock safely."""
        metrics = report_metrics.calculate_finding_metrics(
            FIXTURE_PATH.read_bytes(),
            datetime(2026, 8, 27, 13, 0, tzinfo=timezone.utc),
        )

        self.assertEqual(metrics.vulnerabilities_monthly["August 2026"], 3)


if __name__ == "__main__":
    unittest.main()
