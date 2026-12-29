"""Tests for cover page rendering."""

# Standard Python Libraries
from io import BytesIO
from pathlib import Path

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
