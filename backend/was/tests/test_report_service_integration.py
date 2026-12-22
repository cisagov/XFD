"""Integration tests for ReportLab renderer in report service pipeline."""

# Standard Python Libraries
from datetime import date, datetime
from pathlib import Path
import tempfile

# Third-Party Libraries
import pytest
from was_reports.reporting import model_builder
from was_reports.reporting.report_model import (
    Attachment,
    ChartPaths,
    CoverPageData,
    ReportCardData,
    WasReportModel,
)
from was_reports.resources import report_resource_root


class TestModelBuilder:
    """Test conversion of template_data to WasReportModel."""

    @pytest.fixture
    def sample_template_data(self):
        """Create sample template_data dictionary."""
        return {
            "OrgName": "Test Organization",
            "NumApps": "5",
            "TotInfo": "12",
            "TotVulns": "7",
            "NewVulns": "3",
            "Reopened": "1",
            "Sensitive": "2",
            "DetailsCSV": "vulnerability-list.csv",
            "VulnCSV": "vulns-by-webapp.csv",
            "LinksCrawled": "links-crawled.csv",
            "LinksRejected": "rejected-links.csv",
            "EmailsFound": "emails-found.csv",
            "InfoCSV": "information-list.csv",
            "PdfFile": "",  # No details PDF
        }

    @pytest.fixture
    def sample_output_dir(self):
        """Create a sample output directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    def test_build_report_model_success(self, sample_template_data, sample_output_dir):
        """build_report_model should create WasReportModel from template_data."""
        asset_dir = report_resource_root()
        report_date = date(2026, 12, 15)

        model = model_builder.build_report_model(
            template_data=sample_template_data,
            asset_directory=asset_dir,
            output_directory=sample_output_dir,
            report_date=report_date,
        )

        assert isinstance(model, WasReportModel)
        assert model.cover.org_name == "Test Organization"
        assert model.cover.report_date == "15 Dec 2026"
        assert model.report_card.num_apps == 5
        assert model.report_card.total_vulns == 7

    def test_build_report_model_metrics_conversion(
        self, sample_template_data, sample_output_dir
    ):
        """Metrics should be converted from string to int."""
        asset_dir = report_resource_root()
        report_date = date(2026, 12, 15)

        model = model_builder.build_report_model(
            template_data=sample_template_data,
            asset_directory=asset_dir,
            output_directory=sample_output_dir,
            report_date=report_date,
        )

        # All metrics should be integers
        assert isinstance(model.report_card.num_apps, int)
        assert isinstance(model.report_card.total_info, int)
        assert isinstance(model.report_card.total_vulns, int)
        assert isinstance(model.report_card.new_vulns, int)
        assert isinstance(model.report_card.reopened, int)
        assert isinstance(model.report_card.sensitive, int)

    def test_build_report_model_attachments(
        self, sample_template_data, sample_output_dir
    ):
        """Attachments should be built from template_data."""
        asset_dir = report_resource_root()
        report_date = date(2026, 12, 15)

        model = model_builder.build_report_model(
            template_data=sample_template_data,
            asset_directory=asset_dir,
            output_directory=sample_output_dir,
            report_date=report_date,
        )

        # Should have 6 CSV attachments
        assert len(model.attachments) == 6
        assert model.attachments[0].title == "Findings List"
        assert model.attachments[1].title == "Vulnerabilities by Webapp and Severity"

    def test_build_report_model_no_detail_pdf_when_empty(
        self, sample_template_data, sample_output_dir
    ):
        """Detail PDF should be None when PdfFile is empty."""
        asset_dir = report_resource_root()
        report_date = date(2026, 12, 15)
        sample_template_data["PdfFile"] = ""

        model = model_builder.build_report_model(
            template_data=sample_template_data,
            asset_directory=asset_dir,
            output_directory=sample_output_dir,
            report_date=report_date,
        )

        assert model.detail_pdf is None

    def test_build_report_model_with_detail_pdf(
        self, sample_template_data, sample_output_dir
    ):
        """Detail PDF should be included when PdfFile has content."""
        asset_dir = report_resource_root()
        report_date = date(2026, 12, 15)
        sample_template_data["PdfFile"] = "\\attachfile{details.pdf}"

        model = model_builder.build_report_model(
            template_data=sample_template_data,
            asset_directory=asset_dir,
            output_directory=sample_output_dir,
            report_date=report_date,
        )

        assert model.detail_pdf is not None
        assert model.detail_pdf.title == "Details PDF"

    def test_build_report_model_missing_attachments(self, sample_output_dir):
        """Should handle missing attachment fields gracefully."""
        asset_dir = report_resource_root()
        report_date = date(2026, 12, 15)

        template_data = {
            "OrgName": "Test",
            "NumApps": "1",
            "TotInfo": "0",
            "TotVulns": "0",
            "NewVulns": "0",
            "Reopened": "0",
            "Sensitive": "0",
            # Missing all attachment fields
        }

        model = model_builder.build_report_model(
            template_data=template_data,
            asset_directory=asset_dir,
            output_directory=sample_output_dir,
            report_date=report_date,
        )

        # Should build model with no attachments
        assert len(model.attachments) == 0
        assert model.detail_pdf is None

    def test_build_report_model_org_name_width_calculation(self, sample_output_dir):
        """Org name width should be calculated correctly."""
        asset_dir = report_resource_root()
        report_date = date(2026, 12, 15)

        # Short name
        template_data_short = {
            "OrgName": "Short",
            "NumApps": "1",
            "TotInfo": "0",
            "TotVulns": "0",
            "NewVulns": "0",
            "Reopened": "0",
            "Sensitive": "0",
        }

        model_short = model_builder.build_report_model(
            template_data=template_data_short,
            asset_directory=asset_dir,
            output_directory=sample_output_dir,
            report_date=report_date,
        )

        assert model_short.cover.name_width_cm == 6.0  # < 14 chars

        # Long name
        template_data_long = {
            "OrgName": "A" * 50,
            "NumApps": "1",
            "TotInfo": "0",
            "TotVulns": "0",
            "NewVulns": "0",
            "Reopened": "0",
            "Sensitive": "0",
        }

        model_long = model_builder.build_report_model(
            template_data=template_data_long,
            asset_directory=asset_dir,
            output_directory=sample_output_dir,
            report_date=report_date,
        )

        assert model_long.cover.name_width_cm == 16.0  # >= 45 chars

    def test_build_report_model_zero_metrics(self, sample_output_dir):
        """Should handle zero metrics."""
        asset_dir = report_resource_root()
        report_date = date(2026, 12, 15)

        template_data = {
            "OrgName": "Clean Org",
            "NumApps": "0",
            "TotInfo": "0",
            "TotVulns": "0",
            "NewVulns": "0",
            "Reopened": "0",
            "Sensitive": "0",
        }

        model = model_builder.build_report_model(
            template_data=template_data,
            asset_directory=asset_dir,
            output_directory=sample_output_dir,
            report_date=report_date,
        )

        assert model.report_card.num_apps == 0
        assert model.report_card.total_vulns == 0

    def test_build_report_model_large_metrics(self, sample_output_dir):
        """Should handle large metric values."""
        asset_dir = report_resource_root()
        report_date = date(2026, 12, 15)

        template_data = {
            "OrgName": "Large Org",
            "NumApps": "1000",
            "TotInfo": "50000",
            "TotVulns": "9999",
            "NewVulns": "500",
            "Reopened": "100",
            "Sensitive": "250",
        }

        model = model_builder.build_report_model(
            template_data=template_data,
            asset_directory=asset_dir,
            output_directory=sample_output_dir,
            report_date=report_date,
        )

        assert model.report_card.num_apps == 1000
        assert model.report_card.total_info == 50000
        assert model.report_card.total_vulns == 9999
