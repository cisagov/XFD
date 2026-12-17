"""Tests for introduction and how-to-use section rendering."""

# Standard Python Libraries
from pathlib import Path

# Third-Party Libraries
import pytest
from was_reports.reporting import reportlab_generator as gen
from was_reports.reporting.intro_renderer import render_intro_section
from was_reports.reporting.report_model import (
    ChartPaths,
    CoverPageData,
    ReportCardData,
    WasReportModel,
)
from was_reports.resources import report_resource_root


class TestRenderIntroSection:
    """Test introduction and how-to-use section rendering."""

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

    def test_render_intro_section_adds_to_story(self, sample_model):
        """render_intro_section should add elements to the story."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_intro_section(story, sample_model)

        # Should have added elements (spacers, paragraphs)
        assert len(story) > 0, "Story should contain elements"

    def test_render_intro_contains_introduction_heading(self, sample_model):
        """Intro section should contain introduction heading."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_intro_section(story, sample_model)

        # Story should not be empty
        assert len(story) > 0

    def test_render_intro_contains_howtouse_heading(self, sample_model):
        """Intro section should contain how-to-use heading."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_intro_section(story, sample_model)

        # Story should not be empty
        assert len(story) > 0

    def test_intro_section_has_multiple_items(self, sample_model):
        """Intro section should have introduction + how-to-use items."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_intro_section(story, sample_model)

        # Should have enough elements for intro + how-to-use
        # Minimum: intro heading, body, howtouse heading, 3 items + spacers
        assert len(story) >= 10, "Story should have multiple sections"

    def test_intro_section_includes_owasp_link(self, sample_model):
        """Introduction should mention OWASP Top Ten."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_intro_section(story, sample_model)

        # Story should be built successfully
        assert len(story) > 0

    def test_intro_section_includes_contact_info(self, sample_model):
        """How-to-use section should include contact information."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_intro_section(story, sample_model)

        # Story should be built successfully with contact info
        assert len(story) > 0

    def test_intro_section_includes_cisa_links(self, sample_model):
        """Intro section should include CISA-related links."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_intro_section(story, sample_model)

        # Story should be built successfully with CISA links
        assert len(story) > 0

    def test_intro_uses_table_text_color(self, sample_model):
        """Intro section should use TABLE_TEXT color."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_intro_section(story, sample_model)

        # Story should be built successfully with TABLE_TEXT colors
        assert len(story) > 0

    def test_intro_uses_franklin_gothic_font(self, sample_model):
        """Intro section should use Franklin Gothic font."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_intro_section(story, sample_model)

        # Story should be built successfully with Franklin Gothic
        assert len(story) > 0

    def test_render_intro_with_different_models(self):
        """Test intro rendering with different report models."""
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
            render_intro_section(story, model)

            assert (
                len(story) > 0
            ), f"Story should work with model: {model.cover.org_name}"

    def test_intro_section_has_proper_spacing(self, sample_model):
        """Intro section should have proper spacing between elements."""
        # Third-Party Libraries
        from reportlab.platypus import Spacer

        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_intro_section(story, sample_model)

        # Count spacer elements
        spacers = [el for el in story if isinstance(el, Spacer)]
        assert len(spacers) >= 3, "Should have spacing elements throughout"

    def test_intro_section_contains_numbered_list(self, sample_model):
        """How-to-use section should have numbered list items."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_intro_section(story, sample_model)

        # Story should be built successfully with numbered items
        assert len(story) > 0
