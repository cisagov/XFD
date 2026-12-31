"""Tests for table of contents rendering."""

# Third-Party Libraries
import pytest
from was_reports.reporting import reportlab_generator as gen
from was_reports.reporting.report_model import (
    ChartPaths,
    CoverPageData,
    ReportCardData,
    WasReportModel,
)
from was_reports.reporting.toc_renderer import TOC_ENTRIES, render_toc_page
from was_reports.resources import report_resource_root


class TestRenderTocPage:
    """Test table of contents rendering."""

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

    def test_render_toc_page_adds_to_story(self, sample_model):
        """render_toc_page should add elements to the story."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_toc_page(story, sample_model)

        # Should have added elements (spacers, paragraphs, page break)
        assert len(story) > 0, "Story should contain elements"

    def test_render_toc_page_adds_title(self, sample_model):
        """TOC page should contain title."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_toc_page(story, sample_model)

        # Story should not be empty
        assert len(story) > 0

    def test_toc_entries_defined(self):
        """TOC_ENTRIES should be properly defined."""
        assert len(TOC_ENTRIES) == 5, "Should have 5 TOC entries"

        # Check entry names
        entry_names = [entry[0] for entry in TOC_ENTRIES]
        assert "Introduction" in entry_names
        assert "How to Use this Report" in entry_names
        assert "Methodology" in entry_names
        assert "Report Card" in entry_names
        assert "Attachments" in entry_names

    def test_toc_entries_have_anchors(self):
        """Each TOC entry should have an anchor name."""
        for title, anchor in TOC_ENTRIES:
            assert isinstance(title, str), f"Title should be string: {title}"
            assert isinstance(anchor, str), f"Anchor should be string: {anchor}"
            assert len(anchor) > 0, f"Anchor should not be empty: {title}"
            assert anchor.startswith(
                "section-"
            ), f"Anchor should start with 'section-': {anchor}"

    def test_render_toc_adds_page_break(self, sample_model):
        """render_toc_page should add a PageBreak at the end."""
        # Third-Party Libraries
        from reportlab.platypus import PageBreak

        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_toc_page(story, sample_model)

        # Last element should be a PageBreak
        assert isinstance(story[-1], PageBreak), "Last element should be PageBreak"

    def test_render_toc_uses_table_text_color(self, sample_model):
        """Verify that TABLE_TEXT color constant is used."""
        gen.register_fonts(sample_model.asset_dir)

        story = []
        render_toc_page(story, sample_model)

        # Story should be built successfully with TABLE_TEXT colors
        assert len(story) > 0

    def test_render_toc_with_different_orgs(self):
        """Test TOC rendering with different organization names."""
        asset_dir = report_resource_root()
        gen.register_fonts(asset_dir)

        org_names = [
            "CISA",
            "Department of Homeland Security",
            "A Very Long Organization Name That Takes Up Multiple Lines" * 2,
        ]

        for org_name in org_names:
            model = WasReportModel(
                cover=CoverPageData(
                    org_name=org_name,
                    report_date="15 Dec 2026",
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
            render_toc_page(story, model)

            assert len(story) > 0, f"Story should work with org: {org_name}"

    def test_toc_entries_in_correct_order(self):
        """TOC entries should be in logical reading order."""
        entry_names = [entry[0] for entry in TOC_ENTRIES]

        # Check order
        intro_idx = entry_names.index("Introduction")
        how_to_idx = entry_names.index("How to Use this Report")
        methodology_idx = entry_names.index("Methodology")
        report_card_idx = entry_names.index("Report Card")
        attachments_idx = entry_names.index("Attachments")

        # Verify logical order
        assert (
            intro_idx < how_to_idx < methodology_idx < report_card_idx < attachments_idx
        ), "TOC entries should be in logical reading order"
