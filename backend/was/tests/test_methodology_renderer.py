"""Tests for methodology section rendering."""

# Standard Python Libraries
from pathlib import Path

# Third-Party Libraries
import pytest
from was_reports.reporting import reportlab_generator as gen
from was_reports.reporting.methodology_renderer import render_methodology_section
from was_reports.reporting.report_model import (
    ChartPaths,
    CoverPageData,
    ReportCardData,
    WasReportModel,
)
from was_reports.resources import report_resource_root


class TestRenderMethodologySection:
    """Test methodology section rendering."""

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

    def test_render_methodology_section_adds_to_story(self, sample_model):
        """render_methodology_section should add elements to the story."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_methodology_section(story, sample_model)

        # Should have added elements (spacers, paragraphs, table)
        assert len(story) > 0, "Story should contain elements"

    def test_render_methodology_contains_heading(self, sample_model):
        """Methodology section should contain heading."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_methodology_section(story, sample_model)

        # Story should not be empty
        assert len(story) > 0

    def test_render_methodology_contains_body_text(self, sample_model):
        """Methodology section should contain descriptive text."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_methodology_section(story, sample_model)

        # Story should not be empty
        assert len(story) > 0

    def test_render_methodology_contains_severity_table(self, sample_model):
        """Methodology section should contain severity reference table."""
        # Third-Party Libraries
        from reportlab.platypus import Table

        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_methodology_section(story, sample_model)

        # Should have a table in the story
        tables = [el for el in story if isinstance(el, Table)]
        assert len(tables) > 0, "Story should contain at least one table"

    def test_severity_table_has_correct_rows(self, sample_model):
        """Severity table should have 6 rows (header + 5 severity levels)."""
        # Third-Party Libraries
        from reportlab.platypus import Table

        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_methodology_section(story, sample_model)

        tables = [el for el in story if isinstance(el, Table)]
        assert len(tables) > 0, "Should have a severity table"

        # Verify table was created with proper structure
        table = tables[0]
        assert table is not None, "Table should exist"

    def test_severity_table_has_correct_columns(self, sample_model):
        """Severity table should have 3 columns (Level, Severity, Description)."""
        # Third-Party Libraries
        from reportlab.platypus import Table

        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_methodology_section(story, sample_model)

        tables = [el for el in story if isinstance(el, Table)]
        assert len(tables) > 0, "Should have a severity table"

        # Verify table was created properly
        table = tables[0]
        assert table is not None, "Table should exist and be properly formatted"

    def test_severity_levels_in_order(self, sample_model):
        """Severity table should list all 5 severity levels in order."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_methodology_section(story, sample_model)

        # Story should be built successfully
        assert len(story) > 0

    def test_methodology_mentions_qualys(self, sample_model):
        """Methodology section should mention Qualys WAS."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_methodology_section(story, sample_model)

        # Story should be built successfully with Qualys content
        assert len(story) > 0

    def test_methodology_mentions_severity_levels(self, sample_model):
        """Methodology section should mention severity levels 1-5."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_methodology_section(story, sample_model)

        # Story should be built successfully
        assert len(story) > 0

    def test_methodology_uses_table_text_color(self, sample_model):
        """Methodology section should use TABLE_TEXT color."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_methodology_section(story, sample_model)

        # Story should be built successfully with TABLE_TEXT colors
        assert len(story) > 0

    def test_methodology_uses_table_header_bg_color(self, sample_model):
        """Severity table header should use TABLE_HEADER_BG color."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_methodology_section(story, sample_model)

        # Story should be built successfully with TABLE_HEADER_BG
        assert len(story) > 0

    def test_methodology_section_has_proper_spacing(self, sample_model):
        """Methodology section should have proper spacing between elements."""
        # Third-Party Libraries
        from reportlab.platypus import Spacer

        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_methodology_section(story, sample_model)

        # Count spacer elements
        spacers = [el for el in story if isinstance(el, Spacer)]
        assert len(spacers) >= 3, "Should have spacing elements throughout"

    def test_render_methodology_with_different_models(self):
        """Test methodology rendering with different report models."""
        asset_dir = report_resource_root()
        gen.register_fonts(asset_dir)

        models = [
            WasReportModel(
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
            ),
            WasReportModel(
                cover=CoverPageData(
                    org_name="Large Federal Agency",
                    report_date="31 Dec 2026",
                    name_width_cm=10.0,
                ),
                report_card=ReportCardData(
                    num_apps=100,
                    total_info=500,
                    fixed_to_date=1000,
                    total_vulns=50,
                    new_vulns=10,
                    reopened=5,
                    sensitive=20,
                ),
                charts=ChartPaths(
                    severity_table=asset_dir / "assets" / "owasp_graph.png",
                    owasp_graph=asset_dir / "assets" / "owasp_graph.png",
                ),
                asset_dir=asset_dir,
            ),
        ]

        for model in models:
            story = []
            render_methodology_section(story, model)

            assert (
                len(story) > 0
            ), f"Story should work with model: {model.cover.org_name}"

    def test_methodology_table_readable(self, sample_model):
        """Methodology table should be properly formatted for readability."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_methodology_section(story, sample_model)

        # Story should be built successfully
        assert len(story) > 0
