"""Methodology section renderer for WAS reports."""

# Third-Party Libraries
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
from was_reports.reporting import report_styles as styles
from was_reports.reporting import reportlab_generator as gen
from was_reports.reporting.report_model import WasReportModel


def render_methodology_section(story: list, model: WasReportModel) -> None:
    """
    Render the methodology section with severity reference table.

    Adds static text about Qualys WAS and severity level definitions.

    Args:
        story: Platypus story list to append elements to
        model: WasReportModel with report data
    """
    # Third-Party Libraries
    from reportlab.platypus import NextPageTemplate, PageBreak

    # Ensure methodology is on its own page
    story.append(NextPageTemplate("ContentPage"))
    story.append(PageBreak())
    # Style for section heading
    heading_style = ParagraphStyle(
        name="MethodologyHeading",
        fontName="FranklinGothic-Bold",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left alignment
        spaceAfter=8,
    )

    # Style for body text
    body_style = ParagraphStyle(
        name="MethodologyBody",
        fontName="FranklinGothic",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=4,  # Justified
        spaceAfter=8,
        leading=12,
    )

    # Style for table header
    table_header_style = ParagraphStyle(
        name="TableHeader",
        fontName="FranklinGothic-Bold",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.DHS_WHITE,
        alignment=1,  # Center
    )

    # Style for table cells
    table_cell_style = ParagraphStyle(
        name="TableCell",
        fontName="FranklinGothic",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left
        leading=12,
    )

    # Add spacing at top (reduced)
    story.append(Spacer(1, 0.1 * inch))

    # Methodology heading with TOC anchor
    methodology_heading = Paragraph(
        '<a name="section-methodology"/>Methodology', heading_style
    )
    story.append(methodology_heading)
    story.append(Spacer(1, 0.1 * inch))

    # Methodology body text - paragraph 1
    methodology_text_1 = (
        "The findings in this report were discovered using the Qualys Web Application Scanning (WAS) tool. "
        "The scanner runs a series of tests—called QIDs (Qualys IDs)—to detect known vulnerabilities. "
        "These tests send targeted HTTP requests and analyze responses for signs of security weaknesses or misconfigurations. "
        "The QID database is maintained and regularly updated by Qualys to reflect the evolving threat landscape."
    )
    methodology_para_1 = Paragraph(methodology_text_1, body_style)
    story.append(methodology_para_1)
    story.append(Spacer(1, 0.08 * inch))

    # Methodology body text - paragraph 2
    methodology_text_2 = (
        "Findings are categorized by severity levels from <b>Minimal (Level 1)</b> to <b>Urgent (Level 5)</b>. "
        "See <b>Table 1</b> for detailed descriptions of each severity level and their potential impact."
    )
    methodology_para_2 = Paragraph(methodology_text_2, body_style)
    story.append(methodology_para_2)
    story.append(Spacer(1, 0.08 * inch))

    # Methodology body text - paragraph 3
    methodology_text_3 = (
        "Findings labeled <b>Information Gathered</b> include visible information about the web application's platform, "
        "code, or architecture. It may also include information about users of the web application. While not classified "
        "as vulnerabilities, this data should be reviewed to ensure it aligns with your organization's disclosure policies."
    )
    methodology_para_3 = Paragraph(methodology_text_3, body_style)
    story.append(methodology_para_3)
    story.append(Spacer(1, 0.08 * inch))

    # Methodology body text - paragraph 4
    methodology_text_4 = (
        "Findings labeled <b>Sensitive Content</b> may be detected based on known or custom patterns (credit card numbers, "
        "social security numbers). Intruders may gain access to sensitive content that could result in misuse or other exploits."
    )
    methodology_para_4 = Paragraph(methodology_text_4, body_style)
    story.append(methodology_para_4)
    story.append(Spacer(1, 0.08 * inch))

    # Methodology body text - paragraph 5
    methodology_text_5 = "For detailed results and remediation recommendations, review the <b>Attachments</b> section."
    methodology_para_5 = Paragraph(methodology_text_5, body_style)
    story.append(methodology_para_5)
    story.append(Spacer(1, 0.1 * inch))

    # Build severity table
    severity_data = [
        # Header row
        [
            Paragraph("Level", table_header_style),
            Paragraph("Severity", table_header_style),
            Paragraph("Description", table_header_style),
        ],
        # Level 1
        [
            Paragraph("1", table_cell_style),
            Paragraph("Minimal", table_cell_style),
            Paragraph(
                "Basic information disclosure (e.g. web server type, programming language) might enable intruders to discover other vulnerabilities, "
                "but lack of this information does not make the vulnerability harder to find.",
                table_cell_style,
            ),
        ],
        # Level 2
        [
            Paragraph("2", table_cell_style),
            Paragraph("Medium", table_cell_style),
            Paragraph(
                "Intruders may be able to collect sensitive information about the application platform, such as the precise version of "
                "software used. With this information, intruders can easily exploit known vulnerabilities specific to software versions. Other types of sensitive "
                "information might disclose a few lines of source code or hidden directories.",
                table_cell_style,
            ),
        ],
        # Level 3
        [
            Paragraph("3", table_cell_style),
            Paragraph("Serious", table_cell_style),
            Paragraph(
                "Vulnerabilities at this level typically disclose security-related information that could result in misuse or an exploit. "
                "Examples include source code disclosure or transmitting authentication credentials over non-encrypted channels.",
                table_cell_style,
            ),
        ],
        # Level 4
        [
            Paragraph("4", table_cell_style),
            Paragraph("Critical", table_cell_style),
            Paragraph(
                "Intruders can exploit the vulnerability to gain highly sensitive content or affect other users of the web application. Examples "
                "include certain types of cross-site scripting and SQL injection attacks.",
                table_cell_style,
            ),
        ],
        # Level 5
        [
            Paragraph("5", table_cell_style),
            Paragraph("Urgent", table_cell_style),
            Paragraph(
                "Intruders can exploit the vulnerability to compromise the web application's data store, obtain sensitive information from other "
                "users' accounts, or obtain command execution on a host in the web application's architecture.",
                table_cell_style,
            ),
        ],
    ]

    # Create table with specific widths
    # Let ReportLab auto-size rows for proper header and content display
    severity_table = Table(
        severity_data,
        colWidths=[0.7 * inch, 1.0 * inch, 4.5 * inch],
    )

    # Apply table styling - match legacy simple design
    table_style = TableStyle(
        [
            # Header row - black background with white text
            ("BACKGROUND", (0, 0), (-1, 0), colors.black),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("ALIGN", (0, 0), (-1, 0), "LEFT"),
            ("VALIGN", (0, 0), (-1, 0), "MIDDLE"),
            ("FONTNAME", (0, 0), (-1, 0), "FranklinGothic-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), styles.FONT_SIZE_BASE),
            # Alternating row colors - rows 1,3,5 get light blue, rows 2,4 stay white
            ("BACKGROUND", (0, 1), (-1, 1), colors.white),
            (
                "BACKGROUND",
                (0, 2),
                (-1, 2),
                HexColorToReportlab(styles.METHODOLOGY_ALT_ROW),
            ),
            ("BACKGROUND", (0, 3), (-1, 3), colors.white),
            (
                "BACKGROUND",
                (0, 4),
                (-1, 4),
                HexColorToReportlab(styles.METHODOLOGY_ALT_ROW),
            ),
            ("BACKGROUND", (0, 5), (-1, 5), colors.white),
            # Text styling for all cells
            ("ALIGN", (0, 1), (-1, -1), "LEFT"),
            ("VALIGN", (0, 1), (-1, -1), "TOP"),
            ("FONTNAME", (0, 1), (-1, -1), "FranklinGothic"),
            ("FONTSIZE", (0, 1), (-1, -1), styles.FONT_SIZE_BASE),
            ("TEXTCOLOR", (0, 1), (-1, -1), gen.TABLE_TEXT),
            # Borders - only top and bottom lines, no grid
            ("LINEABOVE", (0, 0), (-1, 0), 1.0, colors.black),
            ("LINEBELOW", (0, -1), (-1, -1), 1.0, colors.black),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ]
    )

    severity_table.setStyle(table_style)
    story.append(severity_table)

    # Add table caption below table
    story.append(Spacer(1, 0.08 * inch))
    table_caption_style = ParagraphStyle(
        name="TableCaption",
        fontName="FranklinGothic-Italic",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=1,  # Center alignment
    )
    table_caption = Paragraph(
        "<i>Table 1: Vulnerability Severity Level Reference</i>", table_caption_style
    )
    story.append(table_caption)

    # Add spacing after table
    story.append(Spacer(1, 0.1 * inch))


def HexColorToReportlab(hex_color_str: str):
    """Convert hex color string to ReportLab color object.

    Args:
        hex_color_str: Hex color string like "#d6e3ec"

    Returns:
        ReportLab HexColor object
    """
    return colors.HexColor(hex_color_str)
