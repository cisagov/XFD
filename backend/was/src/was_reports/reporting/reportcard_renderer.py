"""Report card renderer for WAS reports."""

# Third-Party Libraries
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Image, Paragraph, Spacer, Table, TableStyle
from was_reports.reporting import report_styles as styles
from was_reports.reporting import reportlab_generator as gen
from was_reports.reporting.report_model import WasReportModel


def render_reportcard_section(story: list, model: WasReportModel) -> None:
    """
    Render the report card section with metrics and charts.

    Displays key vulnerability metrics with color coding and embedded chart images.

    Args:
        story: Platypus story list to append elements to
        model: WasReportModel with report card data and chart paths
    """
    # Third-Party Libraries
    from reportlab.platypus import NextPageTemplate, PageBreak

    # Ensure report card is on its own page
    story.append(NextPageTemplate("ContentPage"))
    story.append(PageBreak())

    card_data = model.report_card
    charts = model.charts

    # Style for section heading
    heading_style = ParagraphStyle(
        name="ReportCardHeading",
        fontName="FranklinGothic-Bold",
        fontSize=styles.FONT_SIZE_LARGE,
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left alignment
        spaceAfter=12,
    )

    # Style for metric labels
    label_style = ParagraphStyle(
        name="MetricLabel",
        fontName="FranklinGothic",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left
    )

    # Style for metric values (numbers)
    value_style = ParagraphStyle(
        name="MetricValue",
        fontName="FranklinGothic-Bold",
        fontSize=styles.FONT_SIZE_RCBIGNUM,  # 22pt large numbers
        alignment=1,  # Center
    )

    # Add spacing at top
    story.append(Spacer(1, 0.3 * inch))

    # Report Card heading
    reportcard_heading = Paragraph("Report Card", heading_style)
    story.append(reportcard_heading)
    story.append(Spacer(1, 0.2 * inch))

    # Create metrics table
    # Layout: 3 columns × 3 rows of key metrics
    metrics_data = [
        # Row 1
        [
            _create_metric_cell(
                "Applications Scanned", str(card_data.num_apps), gen.DHS_LIGHT_BLUE
            ),
            _create_metric_cell(
                "Total Vulnerabilities",
                str(card_data.total_vulns),
                _get_color(card_data.total_vulns > 0),
            ),
            _create_metric_cell(
                "New Vulnerabilities",
                str(card_data.new_vulns),
                _get_color(card_data.new_vulns > 0),
            ),
        ],
        # Row 2
        [
            _create_metric_cell(
                "Information Findings", str(card_data.total_info), gen.DHS_LIGHT_BLUE
            ),
            _create_metric_cell(
                "Reopened", str(card_data.reopened), _get_color(card_data.reopened > 0)
            ),
            _create_metric_cell(
                "Sensitive Content",
                str(card_data.sensitive),
                _get_color(card_data.sensitive > 0),
            ),
        ],
        # Row 3
        [
            _create_metric_cell(
                "Fixed to Date",
                str(card_data.fixed_to_date),
                _get_fixed_color(card_data.fixed_to_date),
            ),
            Paragraph("", label_style),  # Empty cell
            Paragraph("", label_style),  # Empty cell
        ],
    ]

    metrics_table = Table(
        metrics_data,
        colWidths=[2.2 * inch, 2.2 * inch, 2.2 * inch],
        rowHeights=0.9 * inch,
    )

    # Apply table styling
    table_style = TableStyle(
        [
            # Borders
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("LEFTPADDING", (0, 0), (-1, -1), 12),
            ("RIGHTPADDING", (0, 0), (-1, -1), 12),
            ("TOPPADDING", (0, 0), (-1, -1), 12),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]
    )

    metrics_table.setStyle(table_style)
    story.append(metrics_table)
    story.append(Spacer(1, 0.3 * inch))

    # Add charts if they exist
    if charts.severity_table.exists():
        severity_heading = Paragraph("Severity Distribution", heading_style)
        story.append(severity_heading)
        story.append(Spacer(1, 0.1 * inch))

        try:
            severity_img = Image(
                str(charts.severity_table),
                width=styles.OWASP_GRAPH_WIDTH_PX
                * 0.0352778,  # Convert pixels to inches (96 DPI)
                height=styles.SEVERITY_TABLE_HEIGHT_PX * 0.0352778,
            )
            story.append(severity_img)
            story.append(Spacer(1, 0.2 * inch))
        except Exception as e:
            story.append(Paragraph(f"[Severity chart unavailable: {e}]", label_style))
            story.append(Spacer(1, 0.2 * inch))

    if charts.owasp_graph.exists():
        owasp_heading = Paragraph("OWASP Top 10 Distribution", heading_style)
        story.append(owasp_heading)
        story.append(Spacer(1, 0.1 * inch))

        try:
            owasp_img = Image(
                str(charts.owasp_graph),
                width=styles.OWASP_GRAPH_WIDTH_PX
                * 0.0352778,  # Convert pixels to inches (96 DPI)
                height=styles.OWASP_GRAPH_HEIGHT_PX * 0.0352778,
            )
            story.append(owasp_img)
            story.append(Spacer(1, 0.3 * inch))
        except Exception as e:
            story.append(Paragraph(f"[OWASP chart unavailable: {e}]", label_style))
            story.append(Spacer(1, 0.3 * inch))


def _create_metric_cell(label: str, value: str, color) -> Paragraph:
    """Create a styled metric cell with label and colored value.

    Args:
        label: Metric label text
        value: Metric value (usually a number)
        color: ReportLab color for the value text

    Returns:
        Paragraph with formatted metric cell
    """
    label_style = ParagraphStyle(
        name="MetricCellLabel",
        fontName="FranklinGothic",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=1,  # Center
    )

    value_style = ParagraphStyle(
        name="MetricCellValue",
        fontName="FranklinGothic-Bold",
        fontSize=styles.FONT_SIZE_RCBIGNUM,  # 22pt
        textColor=color,
        alignment=1,  # Center
    )

    # Create cell content as nested table for better alignment
    cell_content = (
        f"{label}<br/><font size=22 color='#{_color_to_hex(color)}'>{value}</font>"
    )
    return Paragraph(cell_content, label_style)


def _get_color(is_bad: bool):
    """Return green if false (good), red if true (bad).

    Args:
        is_bad: True if metric is in bad state

    Returns:
        ReportLab color object
    """
    if is_bad:
        return gen.METRIC_RED
    return gen.METRIC_GREEN


def _get_fixed_color(fixed_count: int):
    """Return green if >0 (good, items fixed), amber if 0 (warning).

    Args:
        fixed_count: Number of fixed items

    Returns:
        ReportLab color object
    """
    if fixed_count > 0:
        return gen.METRIC_GREEN
    return gen.METRIC_AMBER


def _color_to_hex(color_obj) -> str:
    """Convert ReportLab color to hex string without #.

    Args:
        color_obj: ReportLab color object

    Returns:
        Hex color string (e.g., "5e9732")
    """
    # Handle HexColor
    if hasattr(color_obj, "hexValue"):
        return color_obj.hexValue()

    # Handle CMYKColor - convert to RGB first
    if hasattr(color_obj, "cyan"):
        rgb = color_obj.rgb()
        # rgb() returns a tuple (r, g, b) with values 0-1
        if isinstance(rgb, tuple):
            r = int(rgb[0] * 255)
            g = int(rgb[1] * 255)
            b = int(rgb[2] * 255)
            return f"{r:02x}{g:02x}{b:02x}"
        # Or it might return a Color object
        else:
            r = int(rgb.red * 255)
            g = int(rgb.green * 255)
            b = int(rgb.blue * 255)
            return f"{r:02x}{g:02x}{b:02x}"

    # Fallback
    return "000000"
