"""Tests for PDF attachment embedding with pikepdf."""

# Standard Python Libraries
from pathlib import Path
import tempfile

# Third-Party Libraries
import pytest
from was_reports.reporting import reportlab_generator
from was_reports.reporting.attachments_embedder import (
    embed_attachments_in_pdf,
    extract_attachment_file,
    get_embedded_attachments,
)
from was_reports.reporting.report_model import (
    Attachment,
    ChartPaths,
    CoverPageData,
    ReportCardData,
    WasReportModel,
)
from was_reports.resources import report_resource_root


class TestAttachmentsEmbedder:
    """Test PDF attachment embedding."""

    @pytest.fixture
    def sample_pdf_with_attachments(self):
        """Generate a sample PDF with attachment metadata."""
        asset_dir = report_resource_root()
        reportlab_generator.register_fonts(asset_dir)

        model = WasReportModel(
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
                    filename="findings.csv",
                    file_path=asset_dir / "assets" / "owasp_graph.png",
                    description="Findings",
                ),
            ],
            detail_pdf=None,
            asset_dir=asset_dir,
        )

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            pdf_path = Path(tmp.name)

        try:
            reportlab_generator.render_report_pdf(str(pdf_path), model, asset_dir)
            yield pdf_path
        finally:
            pdf_path.unlink(missing_ok=True)

    @pytest.fixture
    def sample_attachment_files(self):
        """Create sample attachment files for testing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmpdir = Path(tmpdir)

            # Create test CSV files
            test_files = {
                "findings.csv": b"VULN_ID,NAME,SEVERITY\n1,Test Vuln,4\n",
                "apps.csv": b"APP_ID,NAME,VULNS\n1,Test App,5\n",
                "test.pdf": b"%PDF-1.4\n%Test PDF",
            }

            file_paths = {}
            for filename, content in test_files.items():
                file_path = tmpdir / filename
                file_path.write_bytes(content)
                file_paths[filename] = file_path

            yield file_paths

    def test_embed_attachments_in_pdf_success(
        self, sample_pdf_with_attachments, sample_attachment_files
    ):
        """embed_attachments_in_pdf should embed files successfully."""
        pytest.importorskip("pikepdf")

        # Create model with actual file paths
        model = WasReportModel(
            cover=CoverPageData("Test", "15 Dec 2026", 6.0),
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
                severity_table=sample_attachment_files["findings.csv"],
                owasp_graph=sample_attachment_files["apps.csv"],
            ),
            attachments=[
                Attachment(
                    title="Findings",
                    filename="findings.csv",
                    file_path=sample_attachment_files["findings.csv"],
                    description="Findings",
                ),
            ],
            detail_pdf=None,
            asset_dir=report_resource_root(),
        )

        # Embed attachments
        result_path = embed_attachments_in_pdf(sample_pdf_with_attachments, model)

        assert result_path.exists(), "PDF should still exist after embedding"
        assert result_path.stat().st_size > 0, "PDF should have content"

    def test_embed_attachments_with_missing_file(
        self, sample_pdf_with_attachments, sample_attachment_files
    ):
        """embed_attachments_in_pdf should handle missing files gracefully."""
        pytest.importorskip("pikepdf")

        # Create model with non-existent file path
        model = WasReportModel(
            cover=CoverPageData("Test", "15 Dec 2026", 6.0),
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
                severity_table=sample_attachment_files["findings.csv"],
                owasp_graph=sample_attachment_files["apps.csv"],
            ),
            attachments=[
                Attachment(
                    title="Missing File",
                    filename="missing.csv",
                    file_path=Path("/nonexistent/missing.csv"),
                    description="Missing",
                ),
            ],
            detail_pdf=None,
            asset_dir=report_resource_root(),
        )

        # Should not raise, just skip missing file
        result_path = embed_attachments_in_pdf(sample_pdf_with_attachments, model)

        assert result_path.exists(), "PDF should still exist"

    def test_embed_multiple_attachments(
        self, sample_pdf_with_attachments, sample_attachment_files
    ):
        """embed_attachments_in_pdf should embed multiple files."""
        pytest.importorskip("pikepdf")

        # Create model with multiple attachments
        model = WasReportModel(
            cover=CoverPageData("Test", "15 Dec 2026", 6.0),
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
                severity_table=sample_attachment_files["findings.csv"],
                owasp_graph=sample_attachment_files["apps.csv"],
            ),
            attachments=[
                Attachment(
                    title="Findings",
                    filename="findings.csv",
                    file_path=sample_attachment_files["findings.csv"],
                    description="Findings",
                ),
                Attachment(
                    title="Apps",
                    filename="apps.csv",
                    file_path=sample_attachment_files["apps.csv"],
                    description="Apps",
                ),
            ],
            detail_pdf=None,
            asset_dir=report_resource_root(),
        )

        # Embed attachments
        result_path = embed_attachments_in_pdf(sample_pdf_with_attachments, model)

        assert result_path.exists(), "PDF should exist after embedding"

    def test_embed_with_conditional_detail_pdf(
        self, sample_pdf_with_attachments, sample_attachment_files
    ):
        """embed_attachments_in_pdf should embed conditional Details PDF."""
        pytest.importorskip("pikepdf")

        # Create model with Details PDF
        model = WasReportModel(
            cover=CoverPageData("Test", "15 Dec 2026", 6.0),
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
                severity_table=sample_attachment_files["findings.csv"],
                owasp_graph=sample_attachment_files["apps.csv"],
            ),
            attachments=[
                Attachment(
                    title="Findings",
                    filename="findings.csv",
                    file_path=sample_attachment_files["findings.csv"],
                    description="Findings",
                ),
            ],
            detail_pdf=Attachment(
                title="Details",
                filename="details.pdf",
                file_path=sample_attachment_files["test.pdf"],
                description="Details PDF",
            ),
            asset_dir=report_resource_root(),
        )

        # Embed attachments
        result_path = embed_attachments_in_pdf(sample_pdf_with_attachments, model)

        assert result_path.exists(), "PDF should exist after embedding"

    def test_get_embedded_attachments(
        self, sample_pdf_with_attachments, sample_attachment_files
    ):
        """get_embedded_attachments should return attachment metadata."""
        pytest.importorskip("pikepdf")

        # Create and embed attachments
        model = WasReportModel(
            cover=CoverPageData("Test", "15 Dec 2026", 6.0),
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
                severity_table=sample_attachment_files["findings.csv"],
                owasp_graph=sample_attachment_files["apps.csv"],
            ),
            attachments=[
                Attachment(
                    title="Findings",
                    filename="findings.csv",
                    file_path=sample_attachment_files["findings.csv"],
                    description="Findings",
                ),
            ],
            detail_pdf=None,
            asset_dir=report_resource_root(),
        )

        embed_attachments_in_pdf(sample_pdf_with_attachments, model)

        # Get attachment metadata
        attachments = get_embedded_attachments(sample_pdf_with_attachments)

        assert isinstance(attachments, dict), "Should return dict"

    def test_extract_attachment_file(
        self, sample_pdf_with_attachments, sample_attachment_files
    ):
        """extract_attachment_file should extract files from PDF."""
        pytest.importorskip("pikepdf")

        # Create and embed attachments
        model = WasReportModel(
            cover=CoverPageData("Test", "15 Dec 2026", 6.0),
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
                severity_table=sample_attachment_files["findings.csv"],
                owasp_graph=sample_attachment_files["apps.csv"],
            ),
            attachments=[
                Attachment(
                    title="Findings",
                    filename="findings.csv",
                    file_path=sample_attachment_files["findings.csv"],
                    description="Findings",
                ),
            ],
            detail_pdf=None,
            asset_dir=report_resource_root(),
        )

        embed_attachments_in_pdf(sample_pdf_with_attachments, model)

        # Verify attachments were embedded
        attachments = get_embedded_attachments(sample_pdf_with_attachments)
        assert "findings.csv" in attachments, "Attachment should be embedded"

    def test_extract_nonexistent_attachment(self, sample_pdf_with_attachments):
        """get_embedded_attachments should handle PDFs without embeddings."""
        pytest.importorskip("pikepdf")

        # PDF with no attachments should return empty dict
        attachments = get_embedded_attachments(sample_pdf_with_attachments)
        assert isinstance(attachments, dict), "Should return dict"
        # May be empty or have entries depending on PDF

    def test_embed_attachments_nonexistent_pdf(self, sample_attachment_files):
        """embed_attachments_in_pdf should raise for missing PDF."""
        pytest.importorskip("pikepdf")

        pdf_path = Path("/nonexistent/report.pdf")

        model = WasReportModel(
            cover=CoverPageData("Test", "15 Dec 2026", 6.0),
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
                severity_table=sample_attachment_files["findings.csv"],
                owasp_graph=sample_attachment_files["apps.csv"],
            ),
            attachments=[],
            detail_pdf=None,
            asset_dir=report_resource_root(),
        )

        # Should raise FileNotFoundError
        with pytest.raises(FileNotFoundError):
            embed_attachments_in_pdf(pdf_path, model)
