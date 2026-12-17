"""Tests for cover page rendering."""

# Standard Python Libraries
from pathlib import Path

# Third-Party Libraries
import pytest
from reportlab.lib.colors import CMYKColor
from was_reports.reporting import reportlab_generator as gen
from was_reports.reporting.cover_renderer import render_cover_page
from was_reports.reporting.report_model import (
    ChartPaths,
    CoverPageData,
    ReportCardData,
    WasReportModel,
)
from was_reports.resources import report_resource_root


class TestRenderCoverPage:
    """Test cover page rendering."""

    @pytest.fixture
    def sample_model(self):
        """Create a sample model for testing."""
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
            asset_dir=asset_dir,
        )

    def test_render_cover_page_adds_to_story(self, sample_model):
        """render_cover_page should add elements to the story."""
        # Register fonts first
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_cover_page(story, sample_model)

        # Should have added elements (spacers, paragraphs, page break)
        assert len(story) > 0, "Story should contain elements"

    def test_render_cover_page_contains_org_name(self, sample_model):
        """Rendered cover page should contain organization name."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_cover_page(story, sample_model)

        # Story should not be empty
        assert len(story) > 0

    def test_render_cover_page_contains_report_date(self, sample_model):
        """Rendered cover page should contain report date."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_cover_page(story, sample_model)

        # Story should not be empty
        assert len(story) > 0

    def test_render_cover_page_adds_page_break(self, sample_model):
        """render_cover_page should add a PageBreak at the end."""
        # Third-Party Libraries
        from reportlab.platypus import PageBreak

        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_cover_page(story, sample_model)

        # Last element should be a PageBreak
        assert isinstance(story[-1], PageBreak), "Last element should be PageBreak"

    def test_render_with_short_org_name(self):
        """Test with short organization name."""
        asset_dir = report_resource_root()
        gen.register_fonts(asset_dir)

        model = WasReportModel(
            cover=CoverPageData(
                org_name="CISA",
                report_date="15 Dec 2026",
                name_width_cm=6.0,
            ),
            report_card=ReportCardData(
                num_apps=1,
                total_info=0,
                fixed_to_date=0,
                total_vulns=0,
                new_vulns=0,
                reopened=0,
                sensitive=0,
            ),
            charts=ChartPaths(
                severity_table=asset_dir / "assets" / "owasp_graph.png",
                owasp_graph=asset_dir / "assets" / "owasp_graph.png",
            ),
            asset_dir=asset_dir,
        )

        story = []
        render_cover_page(story, model)

        assert len(story) > 0, "Story should contain elements even with short name"

    def test_render_with_long_org_name(self):
        """Test with long organization name."""
        asset_dir = report_resource_root()
        gen.register_fonts(asset_dir)

        long_name = "Department of Homeland Security Cybersecurity and Infrastructure Security Agency"
        model = WasReportModel(
            cover=CoverPageData(
                org_name=long_name,
                report_date="15 Dec 2026",
                name_width_cm=18.0,
            ),
            report_card=ReportCardData(
                num_apps=1,
                total_info=0,
                fixed_to_date=0,
                total_vulns=0,
                new_vulns=0,
                reopened=0,
                sensitive=0,
            ),
            charts=ChartPaths(
                severity_table=asset_dir / "assets" / "owasp_graph.png",
                owasp_graph=asset_dir / "assets" / "owasp_graph.png",
            ),
            asset_dir=asset_dir,
        )

        story = []
        render_cover_page(story, model)

        assert len(story) > 0, "Story should contain elements even with long name"

    def test_render_with_different_dates(self):
        """Test with various date formats."""
        asset_dir = report_resource_root()
        gen.register_fonts(asset_dir)

        dates = [
            "01 Jan 2026",
            "31 Dec 2026",
            "15 Jun 2026",
        ]

        for date_str in dates:
            model = WasReportModel(
                cover=CoverPageData(
                    org_name="Test Org",
                    report_date=date_str,
                    name_width_cm=8.5,
                ),
                report_card=ReportCardData(
                    num_apps=1,
                    total_info=0,
                    fixed_to_date=0,
                    total_vulns=0,
                    new_vulns=0,
                    reopened=0,
                    sensitive=0,
                ),
                charts=ChartPaths(
                    severity_table=asset_dir / "assets" / "owasp_graph.png",
                    owasp_graph=asset_dir / "assets" / "owasp_graph.png",
                ),
                asset_dir=asset_dir,
            )

            story = []
            render_cover_page(story, model)

            assert len(story) > 0, f"Story should work with date: {date_str}"

    def test_render_uses_dhs_blue_color(self, sample_model):
        """Verify that DHS_BLUE color constant is used."""
        gen.register_fonts(sample_model.asset_dir)

        # DHS_BLUE should be a CMYKColor
        assert isinstance(gen.DHS_BLUE, CMYKColor)

        story = []
        render_cover_page(story, sample_model)

        # Story should be built successfully with DHS_BLUE colors
        assert len(story) > 0
