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
        fontSize=styles.FONT_SIZE_LARGE,
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left alignment
        spaceAfter=12,
    )

    # Style for body text
    body_style = ParagraphStyle(
        name="MethodologyBody",
        fontName="FranklinGothic",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=4,  # Justified
        spaceAfter=12,
        leading=14,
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

    # Add spacing at top
    story.append(Spacer(1, 0.3 * inch))

    # Methodology heading
    methodology_heading = Paragraph("Methodology", heading_style)
    story.append(methodology_heading)
    story.append(Spacer(1, 0.2 * inch))

    # Methodology body text
    methodology_text = (
        "This report contains findings from Qualys Web Application Scanning (WAS) assessments. "
        "Qualys WAS identifies vulnerabilities in web applications by analyzing application behavior "
        "and testing for common security flaws. Each finding is assigned a Qualys ID (QID) and "
        "classified by severity level (1-5), where level 5 represents the most critical issues. "
        "The severity levels indicate the potential impact and exploitability of the vulnerability."
    )
    methodology_para = Paragraph(methodology_text, body_style)
    story.append(methodology_para)
    story.append(Spacer(1, 0.3 * inch))

    # Severity table heading
    severity_heading = Paragraph(
        "Vulnerability Severity Level Reference", heading_style
    )
    story.append(severity_heading)
    story.append(Spacer(1, 0.2 * inch))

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
                "Basic information disclosure with minimal security impact.",
                table_cell_style,
            ),
        ],
        # Level 2
        [
            Paragraph("2", table_cell_style),
            Paragraph("Medium", table_cell_style),
            Paragraph("Sensitive platform information disclosure.", table_cell_style),
        ],
        # Level 3
        [
            Paragraph("3", table_cell_style),
            Paragraph("Serious", table_cell_style),
            Paragraph("Security-related information disclosure.", table_cell_style),
        ],
        # Level 4
        [
            Paragraph("4", table_cell_style),
            Paragraph("Critical", table_cell_style),
            Paragraph(
                "Highly sensitive content exposure, XSS, SQL injection, or similar vulnerabilities.",
                table_cell_style,
            ),
        ],
        # Level 5
        [
            Paragraph("5", table_cell_style),
            Paragraph("Urgent", table_cell_style),
            Paragraph(
                "Vulnerabilities that could compromise the data store or allow command execution.",
                table_cell_style,
            ),
        ],
    ]

    # Create table with specific widths
    severity_table = Table(
        severity_data,
        colWidths=[0.8 * inch, 1.2 * inch, 4 * inch],
        rowHeights=0.6 * inch,
    )

    # Apply table styling
    table_style = TableStyle(
        [
            # Header row - DHS_BLUE background
            ("BACKGROUND", (0, 0), (-1, 0), gen.TABLE_HEADER_BG),
            ("TEXTCOLOR", (0, 0), (-1, 0), gen.DHS_WHITE),
            ("ALIGN", (0, 0), (-1, 0), "CENTER"),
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
            ("VALIGN", (0, 1), (-1, -1), "MIDDLE"),
            ("FONTNAME", (0, 1), (-1, -1), "FranklinGothic"),
            ("FONTSIZE", (0, 1), (-1, -1), styles.FONT_SIZE_BASE),
            ("TEXTCOLOR", (0, 1), (-1, -1), gen.TABLE_TEXT),
            # Borders
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ]
    )

    severity_table.setStyle(table_style)
    story.append(severity_table)

    # Add spacing after table
    story.append(Spacer(1, 0.3 * inch))


def HexColorToReportlab(hex_color_str: str):
    """Convert hex color string to ReportLab color object.

    Args:
        hex_color_str: Hex color string like "#d6e3ec"

    Returns:
        ReportLab HexColor object
    """
    return colors.HexColor(hex_color_str)
