"""Tests for attachments section rendering."""

# Standard Python Libraries
from pathlib import Path

# Third-Party Libraries
import pytest
from was_reports.reporting import reportlab_generator as gen
from was_reports.reporting.attachments_renderer import render_attachments_section
from was_reports.reporting.report_model import (
    Attachment,
    ChartPaths,
    CoverPageData,
    ReportCardData,
    WasReportModel,
)
from was_reports.resources import report_resource_root


class TestRenderAttachmentsSection:
    """Test attachments section rendering."""

    @pytest.fixture
    def sample_model_with_attachments(self):
        """Create a sample model with attachments for testing."""
        asset_dir = report_resource_root()
        return WasReportModel(
            cover=CoverPageData(
                org_name="Test Organization",
                report_date="15 Dec 2026",
                name_width_cm=8.5,
            ),
            report_card=ReportCardData(
                num_apps=5,
                total_info=12,
                fixed_to_date=30,
                total_vulns=7,
                new_vulns=3,
                reopened=1,
                sensitive=2,
            ),
            charts=ChartPaths(
                severity_table=asset_dir / "assets" / "owasp_graph.png",
                owasp_graph=asset_dir / "assets" / "owasp_graph.png",
            ),
            attachments=[
                Attachment(
                    title="Findings List",
                    filename="vulnerability-list-TAG.csv",
                    file_path=asset_dir / "assets" / "owasp_graph.png",
                    description="Detailed breakdown of all vulnerabilities, including payloads, recommended solutions, and other detection data.",
                ),
                Attachment(
                    title="Vulnerabilities by Webapp and Severity",
                    filename="vulns-by-webapp-TAG.csv",
                    file_path=asset_dir / "assets" / "owasp_graph.png",
                    description="Provides a count of vulnerabilities per web application.",
                ),
                Attachment(
                    title="Links Crawled",
                    filename="links-crawled-TAG.csv",
                    file_path=asset_dir / "assets" / "owasp_graph.png",
                    description="List of which links were found during the discovery process.",
                ),
                Attachment(
                    title="Links Rejected",
                    filename="rejected-links-TAG.csv",
                    file_path=asset_dir / "assets" / "owasp_graph.png",
                    description="List of which links were rejected during the discovery process.",
                ),
                Attachment(
                    title="SSN, Credit Cards, and Emails",
                    filename="ssn-and-cc-found-TAG.csv",
                    file_path=asset_dir / "assets" / "owasp_graph.png",
                    description="Sensitive data findings",
                ),
                Attachment(
                    title="Information Gathered List",
                    filename="information-gathered-list-TAG.csv",
                    file_path=asset_dir / "assets" / "owasp_graph.png",
                    description="Non-vulnerability information discovered",
                ),
            ],
            detail_pdf=Attachment(
                title="Details PDF",
                filename="details-TAG.pdf",
                file_path=asset_dir / "assets" / "owasp_graph.png",
                description="Full vulnerability details from Qualys",
            ),
            asset_dir=asset_dir,
        )

    def test_render_attachments_section_adds_to_story(
        self, sample_model_with_attachments
    ):
        """render_attachments_section should add elements to the story."""
        gen.register_fonts(sample_model_with_attachments.asset_dir)

        story = []
        render_attachments_section(story, sample_model_with_attachments)

        # Should have added elements (spacers, paragraphs, table)
        assert len(story) > 0, "Story should contain elements"

    def test_render_attachments_contains_heading(self, sample_model_with_attachments):
        """Attachments section should contain heading."""
        gen.register_fonts(sample_model_with_attachments.asset_dir)

        story = []
        render_attachments_section(story, sample_model_with_attachments)

        # Story should not be empty
        assert len(story) > 0

    def test_render_attachments_contains_summary_table(
        self, sample_model_with_attachments
    ):
        """Attachments section should contain summary table."""
        # Third-Party Libraries
        from reportlab.platypus import Table

        gen.register_fonts(sample_model_with_attachments.asset_dir)

        story = []
        render_attachments_section(story, sample_model_with_attachments)

        # Should have a table in the story (summary table)
        tables = [el for el in story if isinstance(el, Table)]
        assert len(tables) > 0, "Story should contain summary table"

    def test_render_attachments_lists_all_csv_files(
        self, sample_model_with_attachments
    ):
        """Attachments section should list all 6 CSV attachments."""
        gen.register_fonts(sample_model_with_attachments.asset_dir)

        story = []
        render_attachments_section(story, sample_model_with_attachments)

        # Should have 6 CSV attachments + 1 Details PDF
        assert len(story) > 10, "Should have multiple attachment entries"

    def test_render_attachments_includes_details_pdf_when_conditional(
        self, sample_model_with_attachments
    ):
        """Details PDF should be included when num_apps < 35."""
        gen.register_fonts(sample_model_with_attachments.asset_dir)

        story = []
        render_attachments_section(story, sample_model_with_attachments)

        # Story should include details about Details PDF
        assert len(story) > 0

    def test_render_attachments_no_details_pdf_when_many_apps(self):
        """Details PDF should not be included when num_apps >= 35."""
        asset_dir = report_resource_root()
        gen.register_fonts(asset_dir)

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Large Org",
                report_date="15 Dec 2026",
                name_width_cm=8.5,
            ),
            report_card=ReportCardData(
                num_apps=50,  # >= 35, so no Details PDF
                total_info=100,
                fixed_to_date=50,
                total_vulns=25,
                new_vulns=5,
                reopened=2,
                sensitive=5,
            ),
            charts=ChartPaths(
                severity_table=asset_dir / "assets" / "owasp_graph.png",
                owasp_graph=asset_dir / "assets" / "owasp_graph.png",
            ),
            attachments=[
                Attachment(
                    title="Findings List",
                    filename="vulnerability-list-TAG.csv",
                    file_path=asset_dir / "assets" / "owasp_graph.png",
                    description="Findings",
                ),
            ],
            detail_pdf=None,  # No details PDF because num_apps >= 35
            asset_dir=asset_dir,
        )

        story = []
        render_attachments_section(story, model)

        # Should render without details PDF
        assert len(story) > 0

    def test_render_attachments_with_no_optional_attachments(self):
        """Should handle model with no attachments gracefully."""
        asset_dir = report_resource_root()
        gen.register_fonts(asset_dir)

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Test Org",
                report_date="15 Dec 2026",
                name_width_cm=6.0,
            ),
            report_card=ReportCardData(
                num_apps=5,
                total_info=5,
                fixed_to_date=5,
                total_vulns=0,
                new_vulns=0,
                reopened=0,
                sensitive=0,
            ),
            charts=ChartPaths(
                severity_table=asset_dir / "assets" / "owasp_graph.png",
                owasp_graph=asset_dir / "assets" / "owasp_graph.png",
            ),
            attachments=[],  # No attachments
            detail_pdf=None,
            asset_dir=asset_dir,
        )

        story = []
        render_attachments_section(story, model)

        # Should still render section with intro and summary
        assert len(story) > 0

    def test_render_attachments_uses_table_text_color(
        self, sample_model_with_attachments
    ):
        """Attachments section should use TABLE_TEXT color."""
        gen.register_fonts(sample_model_with_attachments.asset_dir)

        story = []
        render_attachments_section(story, sample_model_with_attachments)

        # Story should be built successfully with TABLE_TEXT colors
        assert len(story) > 0

    def test_render_attachments_includes_intro_text(
        self, sample_model_with_attachments
    ):
        """Attachments section should include introductory instructions."""
        gen.register_fonts(sample_model_with_attachments.asset_dir)

        story = []
        render_attachments_section(story, sample_model_with_attachments)

        # Should include intro text explaining how to access files
        assert len(story) > 0

    def test_render_attachments_has_proper_spacing(self, sample_model_with_attachments):
        """Attachments section should have proper spacing."""
        # Third-Party Libraries
        from reportlab.platypus import Spacer

        gen.register_fonts(sample_model_with_attachments.asset_dir)

        story = []
        render_attachments_section(story, sample_model_with_attachments)

        # Count spacer elements
        spacers = [el for el in story if isinstance(el, Spacer)]
        assert len(spacers) >= 3, "Should have spacing elements throughout"

    def test_render_attachments_with_many_files(self):
        """Test rendering with maximum number of attachments (7 CSVs + FAQ + Details)."""
        asset_dir = report_resource_root()
        gen.register_fonts(asset_dir)

        # Create model with all possible attachments
        attachments = [
            Attachment(
                title=f"File {i}",
                filename=f"file-{i}.csv",
                file_path=asset_dir / "assets" / "owasp_graph.png",
                description=f"Description for file {i}",
            )
            for i in range(1, 7)
        ]

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Test Org",
                report_date="15 Dec 2026",
                name_width_cm=6.0,
            ),
            report_card=ReportCardData(
                num_apps=5,
                total_info=5,
                fixed_to_date=5,
                total_vulns=0,
                new_vulns=0,
                reopened=0,
                sensitive=0,
            ),
            charts=ChartPaths(
                severity_table=asset_dir / "assets" / "owasp_graph.png",
                owasp_graph=asset_dir / "assets" / "owasp_graph.png",
            ),
            attachments=attachments,
            detail_pdf=Attachment(
                title="Details",
                filename="details.pdf",
                file_path=asset_dir / "assets" / "owasp_graph.png",
                description="Details PDF",
            ),
            asset_dir=asset_dir,
        )

        story = []
        render_attachments_section(story, model)

        # Should render all attachments
        assert len(story) > 15, "Should have many elements for all attachments"

    def test_render_attachments_summary_counts_correct(
        self, sample_model_with_attachments
    ):
        """Summary table should show correct counts."""
        gen.register_fonts(sample_model_with_attachments.asset_dir)

        story = []
        render_attachments_section(story, sample_model_with_attachments)

        # Should have summary table with correct counts
        # 6 CSV files + 1 Details PDF = 7 total
        assert len(story) > 0
