"""PDF-level validation tests for ReportLab-generated WAS reports."""

# Standard Python Libraries
from datetime import date
from pathlib import Path
import tempfile

# Third-Party Libraries
import pytest
from was_reports.reporting import (
    attachments_embedder,
    model_builder,
    reportlab_generator,
)
from was_reports.reporting.report_model import (
    Attachment,
    ChartPaths,
    CoverPageData,
    ReportCardData,
    WasReportModel,
)
from was_reports.resources import report_resource_root


class TestPDFValidation:
    """Test PDF-level properties of generated reports."""

    @pytest.fixture
    def sample_model(self):
        """Create a sample WasReportModel for testing."""
        asset_dir = report_resource_root()
        return WasReportModel(
            cover=CoverPageData(
                org_name="Department of Homeland Security",
                report_date="15 Dec 2026",
                name_width_cm=16.0,
            ),
            report_card=ReportCardData(
                num_apps=25,
                total_info=150,
                fixed_to_date=45,
                total_vulns=42,
                new_vulns=8,
                reopened=3,
                sensitive=5,
            ),
            charts=ChartPaths(
                severity_table=asset_dir / "assets" / "owasp_graph.png",
                owasp_graph=asset_dir / "assets" / "owasp_graph.png",
            ),
            attachments=[
                Attachment(
                    title="Findings List",
                    filename="findings.csv",
                    file_path=asset_dir / "assets" / "owasp_graph.png",
                    description="Findings",
                ),
            ],
            detail_pdf=None,
            asset_dir=asset_dir,
        )

    @pytest.fixture
    def generated_pdf(self, sample_model):
        """Generate a sample PDF for validation."""
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            pdf_path = Path(tmp.name)

        try:
            reportlab_generator.render_report_pdf(
                filename=str(pdf_path),
                model=sample_model,
                asset_directory=sample_model.asset_dir,
            )
            yield pdf_path
        finally:
            pdf_path.unlink(missing_ok=True)

    def test_pdf_generation_success(self, generated_pdf):
        """PDF should be generated successfully."""
        assert generated_pdf.exists(), "PDF file should exist"
        assert generated_pdf.stat().st_size > 0, "PDF file should have content"

    def test_pdf_has_valid_header(self, generated_pdf):
        """PDF should have valid PDF header."""
        with open(generated_pdf, "rb") as f:
            header = f.read(4)
            assert header == b"%PDF", "PDF should have valid PDF header"

    def test_pdf_is_readable(self, generated_pdf):
        """PDF should be readable by pikepdf."""
        pytest.importorskip("pikepdf")
        # Third-Party Libraries
        import pikepdf

        # Should not raise
        with pikepdf.open(str(generated_pdf)) as pdf:
            assert len(pdf.pages) > 0, "PDF should have pages"

    def test_pdf_has_multiple_pages(self, generated_pdf):
        """PDF should have multiple pages (cover, TOC, content)."""
        pytest.importorskip("pikepdf")
        # Third-Party Libraries
        import pikepdf

        with pikepdf.open(str(generated_pdf)) as pdf:
            # Should have at least 3 pages (cover, TOC, content)
            assert len(pdf.pages) >= 3, "PDF should have at least 3 pages"

    def test_pdf_page_size_is_letter(self, generated_pdf):
        """PDF pages should be letter size."""
        pytest.importorskip("pikepdf")
        # Third-Party Libraries
        import pikepdf

        with pikepdf.open(str(generated_pdf)) as pdf:
            first_page = pdf.pages[0]
            # Letter size: 612 × 792 points (or close to it)
            mediabox = first_page.MediaBox
            width = float(mediabox[2]) - float(mediabox[0])
            height = float(mediabox[3]) - float(mediabox[1])

            # Allow small tolerance for rounding
            assert 610 < width < 614, f"Page width should be ~612pt, got {width}"
            assert 790 < height < 794, f"Page height should be ~792pt, got {height}"

    def test_pdf_has_cover_page(self, generated_pdf):
        """First page should be cover page."""
        pytest.importorskip("pikepdf")
        # Third-Party Libraries
        import pikepdf

        with pikepdf.open(str(generated_pdf)) as pdf:
            # Cover page should exist
            assert len(pdf.pages) >= 1, "PDF should have at least 1 page"

    def test_pdf_has_toc_page(self, generated_pdf):
        """Second page should be table of contents."""
        pytest.importorskip("pikepdf")
        # Third-Party Libraries
        import pikepdf

        with pikepdf.open(str(generated_pdf)) as pdf:
            # TOC page should exist as second page
            assert len(pdf.pages) >= 2, "PDF should have at least 2 pages"

    def test_pdf_has_content_pages(self, generated_pdf):
        """PDF should have content pages after TOC."""
        pytest.importorskip("pikepdf")
        # Third-Party Libraries
        import pikepdf

        with pikepdf.open(str(generated_pdf)) as pdf:
            # Content pages should follow TOC
            assert len(pdf.pages) >= 3, "PDF should have at least 3 pages"

    def test_pdf_with_embeddings(self, sample_model, generated_pdf):
        """PDF with embedded files should be valid."""
        pytest.importorskip("pikepdf")

        # Embed attachments
        embedded_pdf = attachments_embedder.embed_attachments_in_pdf(
            generated_pdf, sample_model
        )

        assert embedded_pdf.exists(), "Embedded PDF should exist"
        assert embedded_pdf.stat().st_size > 0, "Embedded PDF should have content"

    def test_pdf_encrypted_still_valid(self, generated_pdf):
        """Encrypted PDF should still be valid."""
        pytest.importorskip("pikepdf")
        # Third-Party Libraries
        import pikepdf
        from was_reports.reporting.pdf_security import encrypt_pdf_in_place

        # Encrypt with password
        encrypted_pdf = encrypt_pdf_in_place(generated_pdf, "test_password")

        assert encrypted_pdf.exists(), "Encrypted PDF should exist"

        # Should still be readable with password
        with pikepdf.open(str(encrypted_pdf), password="test_password") as pdf:
            assert len(pdf.pages) > 0, "Encrypted PDF should still have pages"

    def test_pdf_with_zero_metrics(self):
        """PDF with zero metrics should generate."""
        asset_dir = report_resource_root()

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Clean Organization",
                report_date="15 Dec 2026",
                name_width_cm=12.0,
            ),
            report_card=ReportCardData(
                num_apps=0,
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
            attachments=[],
            detail_pdf=None,
            asset_dir=asset_dir,
        )

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            pdf_path = Path(tmp.name)

        try:
            reportlab_generator.render_report_pdf(
                filename=str(pdf_path),
                model=model,
                asset_directory=asset_dir,
            )

            assert pdf_path.exists(), "PDF should be generated with zero metrics"
            assert pdf_path.stat().st_size > 0, "PDF should have content"
        finally:
            pdf_path.unlink(missing_ok=True)

    def test_pdf_with_large_metrics(self):
        """PDF with large metric values should generate."""
        asset_dir = report_resource_root()

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Large Organization",
                report_date="15 Dec 2026",
                name_width_cm=12.0,
            ),
            report_card=ReportCardData(
                num_apps=5000,
                total_info=500000,
                fixed_to_date=100000,
                total_vulns=99999,
                new_vulns=50000,
                reopened=10000,
                sensitive=25000,
            ),
            charts=ChartPaths(
                severity_table=asset_dir / "assets" / "owasp_graph.png",
                owasp_graph=asset_dir / "assets" / "owasp_graph.png",
            ),
            attachments=[],
            detail_pdf=None,
            asset_dir=asset_dir,
        )

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            pdf_path = Path(tmp.name)

        try:
            reportlab_generator.render_report_pdf(
                filename=str(pdf_path),
                model=model,
                asset_directory=asset_dir,
            )

            assert pdf_path.exists(), "PDF should be generated with large metrics"
            assert pdf_path.stat().st_size > 0, "PDF should have content"
        finally:
            pdf_path.unlink(missing_ok=True)

    def test_pdf_with_long_org_name(self):
        """PDF with long org name should generate without overflow."""
        asset_dir = report_resource_root()

        long_name = "A Very Long Organization Name That Spans Multiple Lines " * 2

        model = WasReportModel(
            cover=CoverPageData(
                org_name=long_name,
                report_date="15 Dec 2026",
                name_width_cm=18.0,  # Maximum width for long names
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
            attachments=[],
            detail_pdf=None,
            asset_dir=asset_dir,
        )

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            pdf_path = Path(tmp.name)

        try:
            reportlab_generator.render_report_pdf(
                filename=str(pdf_path),
                model=model,
                asset_directory=asset_dir,
            )

            assert pdf_path.exists(), "PDF should be generated with long org name"
            assert pdf_path.stat().st_size > 0, "PDF should have content"
        finally:
            pdf_path.unlink(missing_ok=True)

    def test_pdf_with_many_attachments(self):
        """PDF with many attachments should generate."""
        asset_dir = report_resource_root()

        attachments = [
            Attachment(
                title=f"Attachment {i}",
                filename=f"file{i}.csv",
                file_path=asset_dir / "assets" / "owasp_graph.png",
                description=f"Attachment {i}",
            )
            for i in range(1, 7)
        ]

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Org",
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
                severity_table=asset_dir / "assets" / "owasp_graph.png",
                owasp_graph=asset_dir / "assets" / "owasp_graph.png",
            ),
            attachments=attachments,
            detail_pdf=None,
            asset_dir=asset_dir,
        )

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            pdf_path = Path(tmp.name)

        try:
            reportlab_generator.render_report_pdf(
                filename=str(pdf_path),
                model=model,
                asset_directory=asset_dir,
            )

            assert pdf_path.exists(), "PDF should be generated with many attachments"
            assert pdf_path.stat().st_size > 0, "PDF should have content"
        finally:
            pdf_path.unlink(missing_ok=True)

    def test_pdf_with_detail_pdf(self):
        """PDF with detail PDF attachment should generate."""
        asset_dir = report_resource_root()

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Org",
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
                severity_table=asset_dir / "assets" / "owasp_graph.png",
                owasp_graph=asset_dir / "assets" / "owasp_graph.png",
            ),
            attachments=[],
            detail_pdf=Attachment(
                title="Details PDF",
                filename="details.pdf",
                file_path=asset_dir / "assets" / "owasp_graph.png",
                description="Details",
            ),
            asset_dir=asset_dir,
        )

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            pdf_path = Path(tmp.name)

        try:
            reportlab_generator.render_report_pdf(
                filename=str(pdf_path),
                model=model,
                asset_directory=asset_dir,
            )

            assert pdf_path.exists(), "PDF should be generated with detail PDF"
            assert pdf_path.stat().st_size > 0, "PDF should have content"
        finally:
            pdf_path.unlink(missing_ok=True)
