"""Demo script to generate sample WAS report PDFs for visual inspection.

This script generates a sample PDF showing the report structure as features are added.
Run with: pytest tests/test_pdf_demo.py::test_generate_sample_pdf -v -s

The generated PDF will be saved to: /tmp/was_report_demo.pdf
"""

# Standard Python Libraries
from pathlib import Path
import tempfile

# Third-Party Libraries
from was_reports.reporting import reportlab_generator
from was_reports.reporting.report_model import (
    Attachment,
    ChartPaths,
    CoverPageData,
    ReportCardData,
    WasReportModel,
    compute_name_width_cm,
)
from was_reports.resources import report_resource_root


def test_generate_sample_pdf():
    """Generate a sample PDF to visually verify rendering."""
    # Get real asset directory
    asset_dir = report_resource_root()

    # Create sample data
    org_name = "Department of Homeland Security"
    report_date = "15 Dec 2026"
    name_width = compute_name_width_cm(org_name)

    # Create sample attachments
    sample_attachments = [
        Attachment(
            title="Findings List",
            filename="vulnerability-list-DHS.csv",
            file_path=asset_dir / "assets" / "owasp_graph.png",
            description="Complete list of all findings with details",
        ),
        Attachment(
            title="Vulns by Webapp and Severity",
            filename="vulns-by-webapp-DHS.csv",
            file_path=asset_dir / "assets" / "owasp_graph.png",
            description="Vulnerability counts by application and severity level",
        ),
        Attachment(
            title="Links Crawled",
            filename="links-crawled-DHS.csv",
            file_path=asset_dir / "assets" / "owasp_graph.png",
            description="All URLs discovered during scanning",
        ),
        Attachment(
            title="Links Rejected",
            filename="rejected-links-DHS.csv",
            file_path=asset_dir / "assets" / "owasp_graph.png",
            description="URLs rejected during scanning",
        ),
        Attachment(
            title="SSN, Credit Cards, and Emails",
            filename="ssn-and-cc-found-DHS.csv",
            file_path=asset_dir / "assets" / "owasp_graph.png",
            description="Sensitive data findings (if any)",
        ),
        Attachment(
            title="Information Gathered List",
            filename="information-gathered-list-DHS.csv",
            file_path=asset_dir / "assets" / "owasp_graph.png",
            description="Non-vulnerability information discovered",
        ),
    ]

    # Sample Details PDF (included because num_apps < 35)
    sample_detail_pdf = Attachment(
        title="Details PDF",
        filename="details-DHS.pdf",
        file_path=asset_dir / "assets" / "owasp_graph.png",
        description="Full vulnerability details from Qualys",
    )

    # Create model with sample data
    model = WasReportModel(
        cover=CoverPageData(
            org_name=org_name,
            report_date=report_date,
            name_width_cm=name_width,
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
            # Use available PNG from resources for demo
            severity_table=asset_dir / "assets" / "owasp_graph.png",
            owasp_graph=asset_dir / "assets" / "owasp_graph.png",
        ),
        attachments=sample_attachments,
        detail_pdf=sample_detail_pdf,
        asset_dir=asset_dir,
    )

    # Generate PDF to /tmp for easy inspection
    output_path = "/tmp/was_report_demo.pdf"
    result_path = reportlab_generator.render_report_pdf(
        output_path,
        model,
        asset_dir,
    )

    assert result_path.exists(), f"PDF was not created at {output_path}"
    assert result_path.stat().st_size > 0, "PDF file is empty"

    print(f"\n✅ Sample PDF generated: {output_path}")
    print(f"   File size: {result_path.stat().st_size} bytes")
    print(f"   Open with: open {output_path}")
