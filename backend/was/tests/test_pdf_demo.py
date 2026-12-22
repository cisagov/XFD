"""Demo script to generate sample WAS report PDFs for visual inspection.

This script generates a sample PDF showing the report structure as features are added.
Run with: pytest tests/test_pdf_demo.py::test_generate_sample_pdf -v -s

The generated PDF will be saved to: /tmp/was_report_demo.pdf
"""

# Standard Python Libraries
from pathlib import Path
import tempfile

# Third-Party Libraries
from was_reports.reporting import attachments_embedder, reportlab_generator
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

    # Create demo attachment files if they don't exist
    # These are real CSV and PDF files for proper testing
    demo_files_dir = Path("/tmp/was_demo_files")
    demo_files_dir.mkdir(exist_ok=True)

    # CSV attachments 1-6
    csv_data = {
        "1-vulnerability-list-DHS.csv": "Finding ID,Severity,Title\n1,Critical,SQL Injection\n2,High,XSS\n3,Medium,CSRF",
        "2-vulns-by-webapp-DHS.csv": "App,Critical,High,Medium\nApp 1,1,2,3\nApp 2,0,1,2",
        "3-links-crawled-DHS.csv": "Link,Status\nhttps://example.com,200\nhttps://example.com/api,200",
        "4-rejected-links-DHS.csv": "Link,Reason\nhttps://example.com/admin,Forbidden",
        "5-ssn-and-cc-found-DHS.csv": "Pattern,Count\nSSN,3\nCC,5",
        "6-information-gathered-list-DHS.csv": "Type,Count\nTech Stack,8\nAPI,15",
    }

    for filename, content in csv_data.items():
        filepath = demo_files_dir / filename
        if not filepath.exists():
            filepath.write_text(content)

    # Create sample attachments (matching legacy verbiage)
    sample_attachments = [
        Attachment(
            title="Findings List",
            filename="1-vulnerability-list-DHS.csv",
            file_path=demo_files_dir / "1-vulnerability-list-DHS.csv",
            description="Detailed breakdown of all vulnerabilities, including payloads, recommended solutions, and other detection data.",
        ),
        Attachment(
            title="Vulnerabilities by Webapp and Severity",
            filename="2-vulns-by-webapp-DHS.csv",
            file_path=demo_files_dir / "2-vulns-by-webapp-DHS.csv",
            description="Provides a count of vulnerabilities per web application.",
        ),
        Attachment(
            title="Links Crawled",
            filename="3-links-crawled-DHS.csv",
            file_path=demo_files_dir / "3-links-crawled-DHS.csv",
            description="List of which links were found during the discovery process.",
        ),
        Attachment(
            title="Links Rejected",
            filename="4-rejected-links-DHS.csv",
            file_path=demo_files_dir / "4-rejected-links-DHS.csv",
            description="List of which links were rejected during the discovery process.",
        ),
        Attachment(
            title="Social Security, Credit Cards, and Emails",
            filename="5-ssn-and-cc-found-DHS.csv",
            file_path=demo_files_dir / "5-ssn-and-cc-found-DHS.csv",
            description="List of credit card patterns, social security patterns, and email addresses found on webpages.",
        ),
        Attachment(
            title="Information Gathered List",
            filename="6-information-gathered-list-DHS.csv",
            file_path=demo_files_dir / "6-information-gathered-list-DHS.csv",
            description="Detailed breakdown of all informational findings.",
        ),
    ]

    # Static FAQ attachment (always included)
    # Note: In production, this uses asset_dir / "assets" / "CISA-WAS-FAQ.pdf"
    faq_path = demo_files_dir / "7-CISA-WAS-FAQ.pdf"
    if not faq_path.exists():
        # Create a minimal valid PDF
        # Third-Party Libraries
        from reportlab.pdfgen import canvas

        c = canvas.Canvas(str(faq_path))
        c.drawString(50, 750, "CISA Web Application Scanning - FAQ")
        c.drawString(50, 720, "Q: What is WAS?")
        c.drawString(
            70,
            700,
            "A: Web Application Scanning is a vulnerability assessment service.",
        )
        c.save()

    sample_faq = Attachment(
        title="Frequently Asked Questions",
        filename="7-CISA-WAS-FAQ.pdf",
        file_path=faq_path,
        description="List of frequently asked questions and answers about the WAS service.",
    )

    # Sample Details PDF (included because num_apps < 35)
    details_path = demo_files_dir / "8-details-DHS.pdf"
    if not details_path.exists():
        # Create a minimal valid PDF
        # Third-Party Libraries
        from reportlab.pdfgen import canvas

        c = canvas.Canvas(str(details_path))
        c.drawString(50, 750, "Findings List - Details PDF")
        c.drawString(50, 720, "Graphical representation of Attachment 1")
        c.save()

    sample_detail_pdf = Attachment(
        title="Details PDF",
        filename="8-details-DHS.pdf",
        file_path=details_path,
        description="Graphical PDF version of Attachment 1: Findings List",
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
        attachments=sample_attachments + [sample_faq],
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

    # Embed attachments into the generated PDF
    result_path = attachments_embedder.embed_attachments_in_pdf(result_path, model)

    assert result_path.exists(), f"PDF was not created at {output_path}"
    assert result_path.stat().st_size > 0, "PDF file is empty"
