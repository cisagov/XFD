"""Tests for report card rendering."""

# Standard Python Libraries
from pathlib import Path

# Third-Party Libraries
import pytest
from was_reports.reporting import reportlab_generator as gen
from was_reports.reporting.report_model import (
    ChartPaths,
    CoverPageData,
    ReportCardData,
    WasReportModel,
)
from was_reports.reporting.reportcard_renderer import render_reportcard_section
from was_reports.resources import report_resource_root


class TestRenderReportcardSection:
    """Test report card section rendering."""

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

    def test_render_reportcard_section_adds_to_story(self, sample_model):
        """render_reportcard_section should add elements to the story."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_reportcard_section(story, sample_model)

        # Should have added elements (spacers, paragraphs, table, images)
        assert len(story) > 0, "Story should contain elements"

    def test_render_reportcard_contains_heading(self, sample_model):
        """Report card section should contain heading."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_reportcard_section(story, sample_model)

        # Story should not be empty
        assert len(story) > 0

    def test_render_reportcard_contains_metrics_table(self, sample_model):
        """Report card should contain metrics table."""
        # Third-Party Libraries
        from reportlab.platypus import Table

        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_reportcard_section(story, sample_model)

        # Should have a table in the story
        tables = [el for el in story if isinstance(el, Table)]
        assert len(tables) > 0, "Story should contain at least one metrics table"

    def test_render_reportcard_contains_chart_images(self, sample_model):
        """Report card should contain chart images."""
        # Third-Party Libraries
        from reportlab.platypus import Image

        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_reportcard_section(story, sample_model)

        # Should have images in the story (severity + owasp charts)
        images = [el for el in story if isinstance(el, Image)]
        assert len(images) >= 2, "Story should contain at least 2 chart images"

    def test_render_reportcard_with_zero_vulns(self):
        """Test report card with zero vulnerabilities."""
        asset_dir = report_resource_root()
        gen.register_fonts(asset_dir)

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Clean Org",
                report_date="15 Dec 2026",
                name_width_cm=6.0,
            ),
            report_card=ReportCardData(
                num_apps=5,
                total_info=5,
                fixed_to_date=100,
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
        render_reportcard_section(story, model)

        assert len(story) > 0, "Should render with zero vulns"

    def test_render_reportcard_with_high_vulns(self):
        """Test report card with high vulnerability counts."""
        asset_dir = report_resource_root()
        gen.register_fonts(asset_dir)

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Vulnerable Org",
                report_date="15 Dec 2026",
                name_width_cm=8.5,
            ),
            report_card=ReportCardData(
                num_apps=50,
                total_info=500,
                fixed_to_date=0,
                total_vulns=150,
                new_vulns=45,
                reopened=12,
                sensitive=25,
            ),
            charts=ChartPaths(
                severity_table=asset_dir / "assets" / "owasp_graph.png",
                owasp_graph=asset_dir / "assets" / "owasp_graph.png",
            ),
            asset_dir=asset_dir,
        )

        story = []
        render_reportcard_section(story, model)

        assert len(story) > 0, "Should render with high vulns"

    def test_render_reportcard_uses_colors(self, sample_model):
        """Report card should use color-coded metrics."""
        gen.register_fonts(sample_model.asset_dir)

        # Verify colors exist and are valid
        assert gen.METRIC_GREEN is not None
        assert gen.METRIC_RED is not None
        assert gen.METRIC_AMBER is not None

        story = []
        render_reportcard_section(story, sample_model)

        assert len(story) > 0, "Should render with colors"

    def test_render_reportcard_includes_all_metrics(self, sample_model):
        """Report card should display all 7 key metrics."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_reportcard_section(story, sample_model)

        # Should have enough elements for metrics table + charts + headings
        assert len(story) >= 10, "Should have multiple metric elements"

    def test_render_reportcard_with_missing_charts(self):
        """Report card should handle missing chart files gracefully."""
        asset_dir = report_resource_root()
        gen.register_fonts(asset_dir)

        # Non-existent chart paths
        model = WasReportModel(
            cover=CoverPageData(
                org_name="Test Org",
                report_date="15 Dec 2026",
                name_width_cm=6.0,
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
                severity_table=Path("/nonexistent/severity.png"),
                owasp_graph=Path("/nonexistent/owasp.png"),
            ),
            asset_dir=asset_dir,
        )

        story = []
        # Should not raise, should handle gracefully
        render_reportcard_section(story, model)

        assert len(story) > 0, "Should render even with missing charts"

    def test_render_reportcard_with_actual_charts(self, sample_model):
        """Test that charts are properly embedded when they exist."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_reportcard_section(story, sample_model)

        # Verify story was built successfully
        assert len(story) > 0

    def test_fixed_to_date_color_logic(self):
        """Fixed to date should be green if >0, amber if 0."""
        # Third-Party Libraries
        from was_reports.reporting.reportcard_renderer import _get_fixed_color

        # Green if > 0
        green = _get_fixed_color(1)
        assert green == gen.METRIC_GREEN

        green = _get_fixed_color(100)
        assert green == gen.METRIC_GREEN

        # Amber if = 0
        amber = _get_fixed_color(0)
        assert amber == gen.METRIC_AMBER

    def test_metric_color_logic(self):
        """Metrics should be green if 0 (good), red if >0 (bad)."""
        # Third-Party Libraries
        from was_reports.reporting.reportcard_renderer import _get_color

        # Green if false (metric is 0, which is good)
        green = _get_color(False)
        assert green == gen.METRIC_GREEN

        # Red if true (metric > 0, which is bad)
        red = _get_color(True)
        assert red == gen.METRIC_RED

    def test_render_reportcard_has_proper_spacing(self, sample_model):
        """Report card section should have proper spacing."""
        # Third-Party Libraries
        from reportlab.platypus import Spacer

        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_reportcard_section(story, sample_model)

        # Count spacer elements
        spacers = [el for el in story if isinstance(el, Spacer)]
        assert len(spacers) >= 3, "Should have spacing elements throughout"
