"""Build WasReportModel from template_data for ReportLab rendering."""

# Standard Python Libraries
from datetime import date
from pathlib import Path
from typing import Mapping

# Third-Party Libraries
from was_reports.reporting.report_model import (
    Attachment,
    ChartPaths,
    CoverPageData,
    ReportCardData,
    WasReportModel,
    compute_name_width_cm,
)


def build_report_model(
    template_data: Mapping[str, str],
    asset_directory: Path,
    output_directory: Path,
    report_date: date,
) -> WasReportModel:
    """
    Build a WasReportModel from template_data for ReportLab rendering.

    Converts the existing template_data dictionary format used by LaTeX renderer
    into the structured WasReportModel dataclass required by ReportLab.

    Args:
        template_data: Dictionary from report_template_data.build_template_data()
        asset_directory: Path to report assets (fonts, backgrounds, charts)
        output_directory: Path where chart images and CSVs are located
        report_date: Report generation date

    Returns:
        WasReportModel ready for ReportLab rendering
    """
    # Extract cover page data
    org_name = template_data["OrgName"]
    name_width = compute_name_width_cm(org_name)
    report_date_str = report_date.strftime("%d %b %Y")

    cover = CoverPageData(
        org_name=org_name,
        report_date=report_date_str,
        name_width_cm=name_width,
    )

    # Extract report card metrics - convert from string to int
    report_card = ReportCardData(
        num_apps=int(template_data["NumApps"]),
        total_info=int(template_data["TotInfo"]),
        fixed_to_date=0,  # Not provided in template_data, default to 0
        total_vulns=int(template_data["TotVulns"]),
        new_vulns=int(template_data["NewVulns"]),
        reopened=int(template_data["Reopened"]),
        sensitive=int(template_data["Sensitive"]),
    )

    # Locate chart files
    severity_chart = output_directory / "severity_table.png"
    owasp_chart = output_directory / "owasp_graph.png"

    charts = ChartPaths(
        severity_table=severity_chart,
        owasp_graph=owasp_chart,
    )

    # Build attachments list from template data
    attachments = []

    # CSV attachment 1: Findings List (DetailsCSV)
    if "DetailsCSV" in template_data and template_data["DetailsCSV"]:
        attachments.append(
            Attachment(
                title="Findings List",
                filename=template_data["DetailsCSV"],
                file_path=output_directory / template_data["DetailsCSV"],
                description="Complete list of all findings with details",
            )
        )

    # CSV attachment 2: Vulns by Webapp and Severity (VulnCSV)
    if "VulnCSV" in template_data and template_data["VulnCSV"]:
        attachments.append(
            Attachment(
                title="Vulns by Webapp and Severity",
                filename=template_data["VulnCSV"],
                file_path=output_directory / template_data["VulnCSV"],
                description="Vulnerability counts by application and severity level",
            )
        )

    # CSV attachment 3: Links Crawled (LinksCrawled)
    if "LinksCrawled" in template_data and template_data["LinksCrawled"]:
        attachments.append(
            Attachment(
                title="Links Crawled",
                filename=template_data["LinksCrawled"],
                file_path=output_directory / template_data["LinksCrawled"],
                description="All URLs discovered during scanning",
            )
        )

    # CSV attachment 4: Links Rejected (LinksRejected)
    if "LinksRejected" in template_data and template_data["LinksRejected"]:
        attachments.append(
            Attachment(
                title="Links Rejected",
                filename=template_data["LinksRejected"],
                file_path=output_directory / template_data["LinksRejected"],
                description="URLs rejected during scanning",
            )
        )

    # CSV attachment 5: SSN, Credit Cards, Emails (EmailsFound)
    if "EmailsFound" in template_data and template_data["EmailsFound"]:
        attachments.append(
            Attachment(
                title="SSN, Credit Cards, and Emails",
                filename=template_data["EmailsFound"],
                file_path=output_directory / template_data["EmailsFound"],
                description="Sensitive data findings (if any)",
            )
        )

    # CSV attachment 6: Information Gathered (InfoCSV)
    if "InfoCSV" in template_data and template_data["InfoCSV"]:
        attachments.append(
            Attachment(
                title="Information Gathered List",
                filename=template_data["InfoCSV"],
                file_path=output_directory / template_data["InfoCSV"],
                description="Non-vulnerability information discovered",
            )
        )

    # Conditional: Details PDF
    # Check if PdfFile field contains content (non-empty LaTeX block)
    detail_pdf = None
    if "PdfFile" in template_data and template_data["PdfFile"]:
        # Extract filename from LaTeX block if present
        # Format: \attachfile[...]{{assets/details.pdf}}...
        pdf_text = template_data["PdfFile"]
        if "details" in pdf_text.lower():
            # Simple extraction: look for details*.pdf
            detail_pdf = Attachment(
                title="Details PDF",
                filename="details.pdf",
                file_path=output_directory / "details.pdf",
                description="Full vulnerability details from Qualys",
            )

    # Build and return model
    return WasReportModel(
        cover=cover,
        report_card=report_card,
        charts=charts,
        attachments=attachments,
        detail_pdf=detail_pdf,
        asset_dir=asset_directory,
    )
