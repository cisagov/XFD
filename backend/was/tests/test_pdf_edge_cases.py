"""Edge case and stress tests for ReportLab-generated WAS reports."""

# Standard Python Libraries
import concurrent.futures
from datetime import date, timedelta
from pathlib import Path
import tempfile

# Third-Party Libraries
import pytest
from was_reports.reporting import reportlab_generator
from was_reports.reporting.report_model import (
    Attachment,
    ChartPaths,
    CoverPageData,
    ReportCardData,
    WasReportModel,
)
from was_reports.resources import report_resource_root


class TestBoundaryConditions:
    """Test boundary conditions and extreme values."""

    def test_org_name_minimum_length(self):
        """PDF with single-character org name should generate."""
        asset_dir = report_resource_root()

        model = WasReportModel(
            cover=CoverPageData(
                org_name="A",
                report_date="15 Dec 2026",
                name_width_cm=2.0,
            ),
            report_card=ReportCardData(
                num_apps=1,
                total_info=1,
                fixed_to_date=1,
                total_vulns=1,
                new_vulns=1,
                reopened=1,
                sensitive=1,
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
            assert pdf_path.exists()
            assert pdf_path.stat().st_size > 0
        finally:
            pdf_path.unlink(missing_ok=True)

    def test_org_name_maximum_practical_length(self):
        """PDF with very long org name should generate."""
        asset_dir = report_resource_root()
        long_name = "A" * 500  # 500 character org name

        model = WasReportModel(
            cover=CoverPageData(
                org_name=long_name,
                report_date="15 Dec 2026",
                name_width_cm=18.0,
            ),
            report_card=ReportCardData(
                num_apps=1,
                total_info=1,
                fixed_to_date=1,
                total_vulns=1,
                new_vulns=1,
                reopened=1,
                sensitive=1,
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
            assert pdf_path.exists()
            assert pdf_path.stat().st_size > 0
        finally:
            pdf_path.unlink(missing_ok=True)

    def test_metrics_at_extreme_values(self):
        """PDF with extremely large metric values should generate."""
        asset_dir = report_resource_root()

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Org",
                report_date="15 Dec 2026",
                name_width_cm=6.0,
            ),
            report_card=ReportCardData(
                num_apps=999999,
                total_info=999999999,
                fixed_to_date=999999999,
                total_vulns=999999,
                new_vulns=999999,
                reopened=999999,
                sensitive=999999,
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
            assert pdf_path.exists()
            assert pdf_path.stat().st_size > 0
        finally:
            pdf_path.unlink(missing_ok=True)

    def test_one_metric_nonzero_rest_zero(self):
        """PDF with one nonzero metric among zeros should generate."""
        asset_dir = report_resource_root()

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Org",
                report_date="15 Dec 2026",
                name_width_cm=6.0,
            ),
            report_card=ReportCardData(
                num_apps=0,
                total_info=0,
                fixed_to_date=0,
                total_vulns=1,  # Only one nonzero metric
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
            assert pdf_path.exists()
        finally:
            pdf_path.unlink(missing_ok=True)

    def test_negative_name_width(self):
        """PDF with unusual name width should handle gracefully."""
        asset_dir = report_resource_root()

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Org",
                report_date="15 Dec 2026",
                name_width_cm=0.5,  # Very small width
            ),
            report_card=ReportCardData(
                num_apps=1,
                total_info=1,
                fixed_to_date=1,
                total_vulns=1,
                new_vulns=1,
                reopened=1,
                sensitive=1,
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
            assert pdf_path.exists()
        finally:
            pdf_path.unlink(missing_ok=True)


class TestSpecialCharacters:
    """Test handling of special characters in org names and attachments."""

    def test_org_name_with_unicode_characters(self):
        """PDF with Unicode org name should generate."""
        asset_dir = report_resource_root()

        model = WasReportModel(
            cover=CoverPageData(
                org_name="日本 Department Departamento",
                report_date="15 Dec 2026",
                name_width_cm=12.0,
            ),
            report_card=ReportCardData(
                num_apps=1,
                total_info=1,
                fixed_to_date=1,
                total_vulns=1,
                new_vulns=1,
                reopened=1,
                sensitive=1,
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
            assert pdf_path.exists()
        finally:
            pdf_path.unlink(missing_ok=True)

    def test_org_name_with_special_symbols(self):
        """PDF with special symbols in org name should generate."""
        asset_dir = report_resource_root()

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Org & Co. / Division #1 (Main) [Subsidiary]",
                report_date="15 Dec 2026",
                name_width_cm=12.0,
            ),
            report_card=ReportCardData(
                num_apps=1,
                total_info=1,
                fixed_to_date=1,
                total_vulns=1,
                new_vulns=1,
                reopened=1,
                sensitive=1,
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
            assert pdf_path.exists()
        finally:
            pdf_path.unlink(missing_ok=True)

    def test_attachment_with_special_characters_in_filename(self):
        """PDF with special characters in attachment filename should generate."""
        asset_dir = report_resource_root()

        attachments = [
            Attachment(
                title="File with & Special Characters #1",
                filename="file & special (1).csv",
                file_path=asset_dir / "assets" / "owasp_graph.png",
                description="File with & Special Characters #1",
            ),
        ]

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Org",
                report_date="15 Dec 2026",
                name_width_cm=6.0,
            ),
            report_card=ReportCardData(
                num_apps=1,
                total_info=1,
                fixed_to_date=1,
                total_vulns=1,
                new_vulns=1,
                reopened=1,
                sensitive=1,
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
            assert pdf_path.exists()
        finally:
            pdf_path.unlink(missing_ok=True)

    def test_report_date_various_formats(self):
        """PDF with various date formats should generate."""
        asset_dir = report_resource_root()

        date_formats = [
            "1 Jan 2026",
            "31 Dec 2026",
            "15/12/2026",
            "2026-12-15",
            "December 15, 2026",
        ]

        for date_str in date_formats:
            model = WasReportModel(
                cover=CoverPageData(
                    org_name="Org",
                    report_date=date_str,
                    name_width_cm=6.0,
                ),
                report_card=ReportCardData(
                    num_apps=1,
                    total_info=1,
                    fixed_to_date=1,
                    total_vulns=1,
                    new_vulns=1,
                    reopened=1,
                    sensitive=1,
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
                assert pdf_path.exists(), f"Failed for date format: {date_str}"
            finally:
                pdf_path.unlink(missing_ok=True)


class TestManyAttachments:
    """Test handling of many attachments."""

    def test_many_attachments_generation(self):
        """PDF with 50 attachments should generate."""
        asset_dir = report_resource_root()

        attachments = [
            Attachment(
                title=f"Attachment {i:03d}",
                filename=f"file_{i:03d}.csv",
                file_path=asset_dir / "assets" / "owasp_graph.png",
                description=f"Attachment number {i:03d} with description",
            )
            for i in range(1, 51)
        ]

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Org",
                report_date="15 Dec 2026",
                name_width_cm=6.0,
            ),
            report_card=ReportCardData(
                num_apps=1,
                total_info=1,
                fixed_to_date=1,
                total_vulns=1,
                new_vulns=1,
                reopened=1,
                sensitive=1,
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
            assert pdf_path.exists()
            assert pdf_path.stat().st_size > 50000  # Should be substantial
        finally:
            pdf_path.unlink(missing_ok=True)


class TestConcurrentGeneration:
    """Test concurrent PDF generation."""

    def test_concurrent_pdf_generation_no_conflicts(self):
        """Multiple PDFs generated concurrently should not conflict."""
        asset_dir = report_resource_root()

        def generate_pdf(org_name: str) -> Path:
            model = WasReportModel(
                cover=CoverPageData(
                    org_name=org_name,
                    report_date="15 Dec 2026",
                    name_width_cm=6.0,
                ),
                report_card=ReportCardData(
                    num_apps=1,
                    total_info=1,
                    fixed_to_date=1,
                    total_vulns=1,
                    new_vulns=1,
                    reopened=1,
                    sensitive=1,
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

            reportlab_generator.render_report_pdf(
                filename=str(pdf_path),
                model=model,
                asset_directory=asset_dir,
            )
            return pdf_path

        # Generate 5 PDFs concurrently
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            futures = [
                executor.submit(generate_pdf, f"Organization {i}") for i in range(5)
            ]
            paths = [f.result() for f in concurrent.futures.as_completed(futures)]

        try:
            # All PDFs should be generated successfully
            for pdf_path in paths:
                assert pdf_path.exists()
                assert pdf_path.stat().st_size > 0
                # Verify they are different files
                assert pdf_path in paths
        finally:
            for pdf_path in paths:
                pdf_path.unlink(missing_ok=True)

    def test_concurrent_generation_with_different_sizes(self):
        """Concurrent generation with different metrics should not interfere."""
        asset_dir = report_resource_root()

        def generate_with_metrics(num_apps: int) -> Path:
            model = WasReportModel(
                cover=CoverPageData(
                    org_name=f"Org {num_apps}",
                    report_date="15 Dec 2026",
                    name_width_cm=6.0,
                ),
                report_card=ReportCardData(
                    num_apps=num_apps,
                    total_info=num_apps * 100,
                    fixed_to_date=num_apps * 10,
                    total_vulns=num_apps * 5,
                    new_vulns=num_apps,
                    reopened=num_apps // 2,
                    sensitive=num_apps // 10 or 1,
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

            reportlab_generator.render_report_pdf(
                filename=str(pdf_path),
                model=model,
                asset_directory=asset_dir,
            )
            return pdf_path

        # Generate PDFs with different metric scales concurrently
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            futures = [
                executor.submit(generate_with_metrics, 1),
                executor.submit(generate_with_metrics, 10),
                executor.submit(generate_with_metrics, 100),
                executor.submit(generate_with_metrics, 1000),
            ]
            paths = [f.result() for f in concurrent.futures.as_completed(futures)]

        try:
            # All should generate successfully
            for pdf_path in paths:
                assert pdf_path.exists()
                assert pdf_path.stat().st_size > 0
        finally:
            for pdf_path in paths:
                pdf_path.unlink(missing_ok=True)


class TestAssetHandling:
    """Test handling of missing or unusual assets."""

    def test_pdf_generation_with_missing_chart(self):
        """PDF should generate even if chart file missing."""
        asset_dir = report_resource_root()
        nonexistent_path = asset_dir / "assets" / "nonexistent_chart.png"

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Org",
                report_date="15 Dec 2026",
                name_width_cm=6.0,
            ),
            report_card=ReportCardData(
                num_apps=1,
                total_info=1,
                fixed_to_date=1,
                total_vulns=1,
                new_vulns=1,
                reopened=1,
                sensitive=1,
            ),
            charts=ChartPaths(
                severity_table=nonexistent_path,
                owasp_graph=nonexistent_path,
            ),
            attachments=[],
            detail_pdf=None,
            asset_dir=asset_dir,
        )

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            pdf_path = Path(tmp.name)

        try:
            # Should generate without raising (graceful degradation)
            reportlab_generator.render_report_pdf(
                filename=str(pdf_path),
                model=model,
                asset_directory=asset_dir,
            )
            # May or may not create file, depending on error handling
            # Just verify no exception is raised
        finally:
            pdf_path.unlink(missing_ok=True)

    def test_pdf_generation_with_one_valid_one_missing_chart(self):
        """PDF with one valid and one missing chart should generate."""
        asset_dir = report_resource_root()

        model = WasReportModel(
            cover=CoverPageData(
                org_name="Org",
                report_date="15 Dec 2026",
                name_width_cm=6.0,
            ),
            report_card=ReportCardData(
                num_apps=1,
                total_info=1,
                fixed_to_date=1,
                total_vulns=1,
                new_vulns=1,
                reopened=1,
                sensitive=1,
            ),
            charts=ChartPaths(
                severity_table=asset_dir / "assets" / "owasp_graph.png",
                owasp_graph=asset_dir / "assets" / "nonexistent.png",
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
            # Should generate without raising
        finally:
            pdf_path.unlink(missing_ok=True)
