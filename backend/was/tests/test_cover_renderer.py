"""Tests for cover page rendering."""

# Standard Python Libraries
from io import BytesIO
from pathlib import Path
import re

# Third-Party Libraries
import pytest
from pikepdf import Pdf

from was_reports.reporting import cover_page_renderer
from was_reports.reporting.report_model import (
    ChartPaths,
    CoverPageData,
    ReportCardData,
    WasReportModel,
)
from was_reports.resources import report_resource_root


class TestGenerateCoverPage:
    """Test cover page generation with background overlay."""

    @pytest.fixture
    def cover_data(self):
        """Create sample cover page data."""
        return CoverPageData(
            org_name="Test Organization",
            report_date="15 Dec 2026",
            name_width_cm=8.5,
        )

    @pytest.fixture
    def asset_dir(self):
        """Get asset directory."""
        return report_resource_root()

    def test_generate_cover_page_returns_bytes(self, cover_data, asset_dir):
        """generate_cover_page should return PDF bytes."""
        result = cover_page_renderer.generate_cover_page(cover_data, asset_dir)

        assert isinstance(result, bytes), "Should return bytes"
        assert len(result) > 0, "Result should not be empty"

    def test_generate_cover_page_valid_pdf(self, cover_data, asset_dir):
        """Generated cover page should be a valid PDF."""
        result = cover_page_renderer.generate_cover_page(cover_data, asset_dir)

        # Should be readable as PDF
        pdf = Pdf.open(BytesIO(result))
        assert len(pdf.pages) == 1, "Should have one page"
        pdf.close()

    def test_generate_cover_page_missing_background(self, cover_data):
        """Should raise error if background PDF missing."""
        fake_asset_dir = Path("/nonexistent")

        with pytest.raises(FileNotFoundError):
            cover_page_renderer.generate_cover_page(cover_data, fake_asset_dir)

    def test_generate_cover_page_with_short_name(self, asset_dir):
        """Test with short organization name."""
        cover_data = CoverPageData(
            org_name="CISA",
            report_date="15 Dec 2026",
            name_width_cm=6.0,
        )
        result = cover_page_renderer.generate_cover_page(cover_data, asset_dir)

        assert isinstance(result, bytes)
        assert len(result) > 0

    def test_generate_cover_page_with_long_name(self, asset_dir):
        """Test with long organization name."""
        long_name = "Department of Homeland Security Cybersecurity and Infrastructure Security Agency"
        cover_data = CoverPageData(
            org_name=long_name,
            report_date="15 Dec 2026",
            name_width_cm=18.0,
        )
        result = cover_page_renderer.generate_cover_page(cover_data, asset_dir)

        assert isinstance(result, bytes)
        assert len(result) > 0

    def test_generate_cover_page_different_dates(self, asset_dir):
        """Test with various date formats."""
        dates = [
            "01 Jan 2026",
            "31 Dec 2026",
            "15 Jun 2026",
        ]

        for date_str in dates:
            cover_data = CoverPageData(
                org_name="Test Org",
                report_date=date_str,
                name_width_cm=8.5,
            )
            result = cover_page_renderer.generate_cover_page(cover_data, asset_dir)

            assert isinstance(result, bytes), f"Should work with date: {date_str}"


class TestPrependCoverPage:
    """Test prepending cover page to PDF."""

    @pytest.fixture
    def cover_page_bytes(self):
        """Create a sample cover page."""
        cover_data = CoverPageData(
            org_name="Test Organization",
            report_date="15 Dec 2026",
            name_width_cm=8.5,
        )
        asset_dir = report_resource_root()
        return cover_page_renderer.generate_cover_page(cover_data, asset_dir)

    @pytest.fixture
    def temp_pdf_path(self, tmp_path):
        """Create a temporary PDF with 2 pages."""
        from reportlab.lib.pagesizes import letter
        from reportlab.pdfgen import canvas

        pdf_path = tmp_path / "test.pdf"
        c = canvas.Canvas(str(pdf_path), pagesize=letter)

        # Page 1: Table of Contents
        c.drawString(100, 750, "Table of Contents")
        c.showPage()

        # Page 2: Content
        c.drawString(100, 750, "Content Page")
        c.showPage()

        c.save()
        return pdf_path

    def test_prepend_cover_page_to_pdf(self, cover_page_bytes, temp_pdf_path):
        """prepend_cover_page_to_pdf should add cover as first page."""
        result = cover_page_renderer.prepend_cover_page_to_pdf(
            cover_page_bytes, temp_pdf_path
        )

        assert result == temp_pdf_path, "Should return same path"

        # Verify PDF has 3 pages (cover + TOC + content)
        pdf = Pdf.open(str(temp_pdf_path))
        assert len(pdf.pages) == 3, "Should have 3 pages after prepending"
        pdf.close()

    def test_prepend_cover_page_nonexistent_pdf(self, cover_page_bytes, tmp_path):
        """Should raise error if PDF doesn't exist."""
        fake_path = tmp_path / "nonexistent.pdf"

        with pytest.raises(FileNotFoundError):
            cover_page_renderer.prepend_cover_page_to_pdf(cover_page_bytes, fake_path)

    def test_prepend_cover_page_modifies_in_place(
        self, cover_page_bytes, temp_pdf_path
    ):
        """prepend_cover_page_to_pdf should modify the PDF in-place."""
        pdf_before = Pdf.open(str(temp_pdf_path))
        pages_before = len(pdf_before.pages)
        pdf_before.close()

        cover_page_renderer.prepend_cover_page_to_pdf(cover_page_bytes, temp_pdf_path)

        pdf_after = Pdf.open(str(temp_pdf_path))
        pages_after = len(pdf_after.pages)
        pdf_after.close()

        assert pages_after == pages_before + 1, "Should add one page"


class TestCoverPageAlignment:
    """Test overlay text alignment with background PDF title."""

    @pytest.fixture
    def cover_data(self):
        """Create sample cover page data."""
        return CoverPageData(
            org_name="Test Organization",
            report_date="15 Dec 2026",
            name_width_cm=8.5,
        )

    @pytest.fixture
    def asset_dir(self):
        """Get asset directory."""
        return report_resource_root()

    def test_positioning_constants_alignment(self):
        """Verify overlay coordinates position text below embedded title with spacing.

        Layout requirements (from legacy design):
        - Organization name positioned below "Web Application Scanning Report" title
        - Right offset from title start position
        - X-coordinate: 1.0in from left (right offset)
        - Y-coordinate: approximately 3.8in from bottom (with clear separation from title)
        """
        from reportlab.lib.units import inch

        # Verify constants for proper page layout
        assert cover_page_renderer.ORG_NAME_X == 1.0 * inch, \
            f"ORG_NAME_X should be 1.0in for right offset alignment, got {cover_page_renderer.ORG_NAME_X/inch:.2f}in"

        assert cover_page_renderer.ORG_NAME_Y == 3.8 * inch, \
            f"ORG_NAME_Y should be 3.8in (with clear separation from title), got {cover_page_renderer.ORG_NAME_Y/inch:.2f}in"

    def test_cover_page_contains_text_at_expected_position(self, cover_data, asset_dir):
        """Test that generated PDF places text at expected coordinates.

        This test verifies that the overlay text is actually positioned
        where we expect it to be in the final PDF by analyzing the
        content stream.
        """
        result = cover_page_renderer.generate_cover_page(cover_data, asset_dir)

        # Parse the PDF and extract text positioning information
        pdf = Pdf.open(BytesIO(result))
        page = pdf.pages[0]

        # Read content stream to verify text positioning operators
        if page.Contents:
            content_bytes = page.Contents.read_bytes()
            content_str = content_bytes.decode('latin-1', errors='ignore')

            # Look for Tm (text matrix) positioning operators that set coordinates
            # Pattern: (x y Tm) - moves text position
            tm_pattern = r'([\d.-]+)\s+([\d.-]+)\s+Tm'
            matches = re.findall(tm_pattern, content_str)

            # We should have many positioning operators (background + overlay)
            assert len(matches) >= 3, \
                f"Expected at least 3 Tm operators (background + overlay), got {len(matches)}"

            # Find overlay text positioning: org_name should be at ~273.6pt (3.8in from bottom)
            # with right offset alignment (~72pt from left = 1.0in)
            # (not at the beginning, since background PDF content comes first)
            expected_x = 1.0 * 72  # inches to points (72.0pt)
            expected_y = 3.8 * 72  # inches to points (273.6pt)

            # Search for org_name positioning in overlay section (usually near end)
            overlay_x_found = False
            overlay_y_found = False

            for x, y in matches:
                x_pt = float(x)
                y_pt = float(y)
                # Check if this position matches our org_name coordinates
                if abs(x_pt - expected_x) < 2.0 and abs(y_pt - expected_y) < 2.0:
                    overlay_x_found = True
                    overlay_y_found = True
                    break

            assert overlay_x_found, \
                f"Could not find org_name text at expected X coordinate ~{expected_x:.1f}pt"

            assert overlay_y_found, \
                f"Could not find org_name text at expected Y coordinate ~{expected_y:.1f}pt"

        pdf.close()

    def test_page_number_position_preserved(self, cover_data, asset_dir):
        """Verify page number position is not affected by alignment fix."""
        from reportlab.lib.units import inch
        from was_reports.reporting import report_styles as styles

        result = cover_page_renderer.generate_cover_page(cover_data, asset_dir)

        # Page number should stay in bottom right
        expected_page_num_x = 8.5 * inch - styles.MARGIN_RIGHT_IN * inch
        expected_page_num_y = 0.5 * inch

        # Verify constants haven't changed
        assert cover_page_renderer.PAGE_NUMBER_X == expected_page_num_x
        assert cover_page_renderer.PAGE_NUMBER_Y == expected_page_num_y
