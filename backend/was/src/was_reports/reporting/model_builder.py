"""Build WasReportModel from template_data for ReportLab rendering."""

# Standard Python Libraries
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Mapping, Optional

# Third-Party Libraries
from was_reports.reporting.report_model import (
    Attachment,
    ChartPaths,
    CoverPageData,
    OWASPCategoryBreakdown,
    ReportCardData,
    SeverityData,
    WasReportModel,
    compute_name_width_cm,
)
from was_reports.reporting import report_metrics
from was_reports.reporting.report_transformer import (
    OPEN_VULNERABILITY_STATUSES,
    normalize_finding_status,
    parse_finding_datetime,
    parse_report,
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
                filename=f"1-{template_data['DetailsCSV']}",
                file_path=output_directory / template_data["DetailsCSV"],
                description="Detailed breakdown of all vulnerabilities, including payloads, recommended solutions, and other detection data.",
            )
        )

    # CSV attachment 2: Vulns by Webapp and Severity (VulnCSV)
    if "VulnCSV" in template_data and template_data["VulnCSV"]:
        attachments.append(
            Attachment(
                title="Vulnerabilities by Webapp and Severity",
                filename=f"2-{template_data['VulnCSV']}",
                file_path=output_directory / template_data["VulnCSV"],
                description="Provides a count of vulnerabilities per web application.",
            )
        )

    # CSV attachment 3: Links Crawled (LinksCrawled)
    if "LinksCrawled" in template_data and template_data["LinksCrawled"]:
        attachments.append(
            Attachment(
                title="Links Crawled",
                filename=f"3-{template_data['LinksCrawled']}",
                file_path=output_directory / template_data["LinksCrawled"],
                description="List of which links were found during the discovery process.",
            )
        )

    # CSV attachment 4: Links Rejected (LinksRejected)
    if "LinksRejected" in template_data and template_data["LinksRejected"]:
        attachments.append(
            Attachment(
                title="Links Rejected",
                filename=f"4-{template_data['LinksRejected']}",
                file_path=output_directory / template_data["LinksRejected"],
                description="List of which links were rejected during the discovery process.",
            )
        )

    # CSV attachment 5: SSN, Credit Cards, Emails (EmailsFound)
    if "EmailsFound" in template_data and template_data["EmailsFound"]:
        attachments.append(
            Attachment(
                title="Social Security, Credit Cards, and Emails",
                filename=f"5-{template_data['EmailsFound']}",
                file_path=output_directory / template_data["EmailsFound"],
                description="List of credit card patterns, social security patterns, and email addresses found on webpages.",
            )
        )

    # CSV attachment 6: Information Gathered (InfoCSV)
    if "InfoCSV" in template_data and template_data["InfoCSV"]:
        attachments.append(
            Attachment(
                title="Information Gathered List",
                filename=f"6-{template_data['InfoCSV']}",
                file_path=output_directory / template_data["InfoCSV"],
                description="Detailed breakdown of all informational findings.",
            )
        )

    # Static attachment 7: Frequently Asked Questions (always included)
    attachments.append(
        Attachment(
            title="Frequently Asked Questions",
            filename="7-CISA-WAS-FAQ.pdf",
            file_path=asset_directory / "assets" / "CISA-WAS-FAQ.pdf",
            description="List of frequently asked questions and answers about the WAS service.",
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
                filename="8-details.pdf",
                file_path=output_directory / "details.pdf",
                description="Graphical PDF version of Attachment 1: Findings List",
            )

    # Extract severity and OWASP data if report XML is available
    severity_data = None
    owasp_breakdown = []
    if "ReportXML" in template_data and template_data["ReportXML"]:
        try:
            severity_data = _extract_severity_data(template_data["ReportXML"])
            owasp_breakdown = _extract_owasp_breakdown(template_data["ReportXML"])
        except Exception as e:
            # If extraction fails, log but continue (data is optional)
            import logging

            logger = logging.getLogger(__name__)
            logger.warning(f"Failed to extract severity/OWASP data: {e}")

    # Build and return model
    return WasReportModel(
        cover=cover,
        report_card=report_card,
        charts=charts,
        attachments=attachments,
        detail_pdf=detail_pdf,
        severity_data=severity_data,
        owasp_breakdown=owasp_breakdown,
        asset_dir=asset_directory,
    )


def _extract_severity_data(report_xml_str: str) -> Optional[SeverityData]:
    """Extract severity level counts and max ages from Qualys XML report."""
    try:
        # Parse XML using existing transformer
        report = parse_report(report_xml_str)

        # Get severity totals (returns tuple of 5 strings: lev1-5)
        severity_tuple = report_metrics.calculate_severity_totals(report_xml_str)
        counts = [int(s) for s in severity_tuple]

        # Calculate max age per severity level
        max_ages = _calculate_max_ages_per_severity(report)

        return SeverityData(
            level1_count=counts[0],
            level2_count=counts[1],
            level3_count=counts[2],
            level4_count=counts[3],
            level5_count=counts[4],
            level1_max_age_days=max_ages[0],
            level2_max_age_days=max_ages[1],
            level3_max_age_days=max_ages[2],
            level4_max_age_days=max_ages[3],
            level5_max_age_days=max_ages[4],
        )
    except Exception as e:
        import logging

        logger = logging.getLogger(__name__)
        logger.warning(f"Failed to extract severity data: {e}")
        return None


def _calculate_max_ages_per_severity(report) -> list[int]:
    """Calculate max age in days for each severity level (1-5)."""
    max_ages = [0, 0, 0, 0, 0]  # Initialize for levels 1-5

    try:
        current_time = datetime.now(timezone.utc)
        glossary = {
            str(qid.QID): str(qid.SEVERITY)
            for qid in report.xpath("./GLOSSARY/QID_LIST/QID")
        }

        # Find max age for each severity level
        for finding in report.xpath(
            "./RESULTS/VULNERABILITY_LIST/VULNERABILITY | "
            "./RESULTS/WEB_APPLICATION/VULNERABILITY_LIST/VULNERABILITY"
        ):
            status = normalize_finding_status(str(finding.STATUS))
            if status not in OPEN_VULNERABILITY_STATUSES:
                continue

            qid = str(finding.QID)
            severity_str = glossary.get(qid, "")

            if severity_str not in ("1", "2", "3", "4", "5"):
                continue

            severity_idx = int(severity_str) - 1
            first_detected = str(finding.FIRST_TIME_DETECTED)

            if first_detected and first_detected.strip():
                try:
                    detected_time = parse_finding_datetime(first_detected)
                    age_days = (current_time - detected_time).days
                    max_ages[severity_idx] = max(max_ages[severity_idx], age_days)
                except (ValueError, AttributeError):
                    # Skip if date parsing fails
                    pass

        return max_ages
    except Exception as e:
        import logging

        logger = logging.getLogger(__name__)
        logger.warning(f"Failed to calculate max ages: {e}")
        return [0, 0, 0, 0, 0]


def _extract_owasp_breakdown(report_xml_str: str) -> list[OWASPCategoryBreakdown]:
    """Extract OWASP Top 10 breakdown by severity from Qualys XML report."""
    # OWASP Top 10 (2021) categories
    OWASP_CATEGORIES = {
        "A1": "Broken Access Control",
        "A2": "Cryptographic Failures",
        "A3": "Injection",
        "A4": "Insecure Design",
        "A5": "Security Misconfiguration",
        "A6": "Vulnerable and Outdated Components",
        "A7": "Identification and Authentication Failures",
        "A8": "Software and Data Integrity Failures",
        "A9": "Security Logging and Monitoring Failures",
        "A10": "Server-Side Request Forgery (SSRF)",
    }

    try:
        report = parse_report(report_xml_str)

        # Build OWASP counts: owasp_code -> [lev1, lev2, lev3, lev4, lev5]
        owasp_counts = {code: [0, 0, 0, 0, 0] for code in OWASP_CATEGORIES.keys()}

        # Get QID-to-OWASP mapping
        glossary = {
            str(qid.QID): (
                str(qid.SEVERITY),
                str(qid.OWASP) if qid.OWASP is not None else "None",
            )
            for qid in report.xpath("./GLOSSARY/QID_LIST/QID")
        }

        # Count open findings by OWASP category and severity
        for finding in report.xpath(
            "./RESULTS/VULNERABILITY_LIST/VULNERABILITY | "
            "./RESULTS/WEB_APPLICATION/VULNERABILITY_LIST/VULNERABILITY"
        ):
            status = normalize_finding_status(str(finding.STATUS))
            if status not in OPEN_VULNERABILITY_STATUSES:
                continue

            qid = str(finding.QID)
            severity_str, owasp_code = glossary.get(qid, ("", "None"))

            # Skip if severity or OWASP code invalid
            if severity_str not in ("1", "2", "3", "4", "5"):
                continue
            if owasp_code not in owasp_counts:
                continue

            severity_idx = int(severity_str) - 1
            owasp_counts[owasp_code][severity_idx] += 1

        # Build result list in order A1-A10
        result = []
        for code in sorted(OWASP_CATEGORIES.keys()):
            counts = owasp_counts[code]
            result.append(
                OWASPCategoryBreakdown(
                    code=code,
                    name=OWASP_CATEGORIES[code],
                    level1_count=counts[0],
                    level2_count=counts[1],
                    level3_count=counts[2],
                    level4_count=counts[3],
                    level5_count=counts[4],
                )
            )

        return result
    except Exception as e:
        import logging

        logger = logging.getLogger(__name__)
        logger.warning(f"Failed to extract OWASP breakdown: {e}")
        return []
