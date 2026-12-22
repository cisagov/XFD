"""Report card renderer for WAS reports."""

# Third-Party Libraries
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Image, Paragraph, Spacer, Table, TableStyle
from was_reports.reporting import report_styles as styles
from was_reports.reporting import reportlab_generator as gen
from was_reports.reporting.report_model import (
    OWASPCategoryBreakdown,
    SeverityData,
    WasReportModel,
)


def render_reportcard_section(
    story: list, model: WasReportModel, asset_directory=None
) -> None:
    """
    Render the report card section with metrics and charts.

    Displays key vulnerability metrics with color coding and embedded chart images.

    Args:
        story: Platypus story list to append elements to
        model: WasReportModel with report card data and chart paths
        asset_directory: Path to assets directory for logo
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
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left alignment
        spaceAfter=12,
    )

    # Add spacing at top
    story.append(Spacer(1, 0.2 * inch))

    # Report Card heading with TOC anchor
    reportcard_heading = Paragraph(
        '<a name="section-report-card"/>Report Card', heading_style
    )
    story.append(reportcard_heading)
    story.append(Spacer(1, 0.15 * inch))

    # Create the two-panel report card layout
    # Left panel: WAS REPORT CARD with 3 metrics
    # Right panel: HIGH LEVEL FINDINGS with 4 metrics in 2x2 grid
    _create_report_card_layout(story, card_data, asset_directory)

    story.append(Spacer(1, 0.2 * inch))

    # Add severity and OWASP data tables if data is available
    if model.severity_data:
        severity_table_heading = Paragraph(
            "Vulnerabilities: Age and Severity", heading_style
        )
        story.append(severity_table_heading)
        story.append(Spacer(1, 0.08 * inch))

        severity_table = _create_severity_table(model.severity_data)
        story.append(severity_table)
        story.append(Spacer(1, 0.15 * inch))

    if model.owasp_breakdown:
        owasp_table_heading = Paragraph(
            "Vulnerabilities: OWASP Top 10", heading_style
        )
        story.append(owasp_table_heading)
        story.append(Spacer(1, 0.08 * inch))

        owasp_table = _create_owasp_table(model.owasp_breakdown)
        story.append(owasp_table)
        story.append(Spacer(1, 0.15 * inch))

    # Add charts if they exist (without section headings - tables above serve that purpose)
    if charts.severity_table.exists():
        try:
            severity_img = Image(
                str(charts.severity_table),
                width=styles.OWASP_GRAPH_WIDTH_PX
                * 0.0352778,  # Convert pixels to inches (96 DPI)
                height=styles.SEVERITY_TABLE_HEIGHT_PX * 0.0352778,
            )
            story.append(severity_img)
            story.append(Spacer(1, 0.15 * inch))
        except Exception as e:
            story.append(Paragraph(f"[Severity chart unavailable: {e}]", heading_style))
            story.append(Spacer(1, 0.15 * inch))

    if charts.owasp_graph.exists():
        try:
            owasp_img = Image(
                str(charts.owasp_graph),
                width=styles.OWASP_GRAPH_WIDTH_PX
                * 0.0352778,  # Convert pixels to inches (96 DPI)
                height=styles.OWASP_GRAPH_HEIGHT_PX * 0.0352778,
            )
            story.append(owasp_img)
            story.append(Spacer(1, 0.2 * inch))
        except Exception as e:
            story.append(Paragraph(f"[OWASP chart unavailable: {e}]", heading_style))
            story.append(Spacer(1, 0.2 * inch))


def _create_report_card_layout(story, card_data, asset_directory=None) -> None:
    """Create the two-panel report card layout matching legacy design.

    Args:
        story: Platypus story list
        card_data: Report card data with metrics
        asset_directory: Path to assets directory for logo
    """
    # Create label and value styles
    metric_label_style = ParagraphStyle(
        name="MetricLabel",
        fontName="FranklinGothic",
        fontSize=9,
        textColor=colors.white,
        alignment=1,  # Center
    )

    metric_value_style = ParagraphStyle(
        name="MetricValue",
        fontName="FranklinGothic-Bold",
        fontSize=20,
        alignment=1,  # Center
    )

    findings_label_style = ParagraphStyle(
        name="FindingsLabel",
        fontName="FranklinGothic",
        fontSize=8,
        textColor=gen.TABLE_TEXT,
        alignment=1,  # Center
    )

    findings_value_style = ParagraphStyle(
        name="FindingsValue",
        fontName="FranklinGothic-Bold",
        fontSize=18,
        alignment=1,  # Center
    )

    # Left panel - WAS REPORT CARD (light blue background)
    left_panel = _create_left_panel(card_data, metric_label_style, metric_value_style)

    # Right panel - HIGH LEVEL FINDINGS (white background with 2x2 grid)
    right_panel = _create_right_panel(
        card_data, findings_label_style, findings_value_style
    )

    # Add CISA logo image if available
    logo_img = None
    if asset_directory:
        # Standard Python Libraries
        from pathlib import Path

        logo_path = Path(asset_directory) / "assets" / "CISA_Logo.png"
        if logo_path.exists():
            logo_img = Image(str(logo_path), width=0.6 * inch, height=0.6 * inch)

    # Combine panels into a table - add logo to right panel
    if logo_img:
        # Create a table with logo on top right
        logo_spacer = Spacer(1, 0)
        right_with_logo = Table(
            [[logo_img], [right_panel]],
            colWidths=[4.2 * inch],
            rowHeights=[0.7 * inch, 0.5 * inch],
        )
        right_with_logo.setStyle(
            TableStyle(
                [
                    ("ALIGN", (0, 0), (-1, 0), "RIGHT"),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ]
            )
        )
        layout_table = Table(
            [[left_panel, right_with_logo]],
            colWidths=[2.8 * inch, 4.2 * inch],
        )
    else:
        layout_table = Table(
            [[left_panel, right_panel]],
            colWidths=[2.8 * inch, 4.2 * inch],
            rowHeights=[1.2 * inch],
        )

    layout_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )

    story.append(layout_table)


def _create_left_panel(card_data, label_style, value_style):
    """Create left panel with WAS REPORT CARD and 3 metrics.

    Args:
        card_data: Report card data
        label_style: Style for labels
        value_style: Style for values

    Returns:
        Table representing left panel
    """
    # Light blue background color for left panel
    light_blue = colors.HexColor("#B8D4E8")

    # Header style for "WAS REPORT CARD"
    header_style = ParagraphStyle(
        name="CardHeader",
        fontName="FranklinGothic-Bold",
        fontSize=10,
        textColor=colors.white,
        alignment=1,
        backColor=colors.HexColor("#1F4D7A"),
    )

    # Create left panel content
    left_data = [
        [Paragraph("WAS REPORT CARD", header_style)],
        [Spacer(1, 0.08 * inch)],
        [Paragraph(f"<b>{card_data.num_apps}</b>", value_style)],
        [Paragraph("Total Webapps", label_style)],
        [Spacer(1, 0.08 * inch)],
        [Paragraph(f"<b>{card_data.total_info}</b>", value_style)],
        [Paragraph("Information Gathered", label_style)],
        [Spacer(1, 0.08 * inch)],
        [
            Paragraph(
                f"<b><font color='{_get_metric_hex(_get_fixed_color(card_data.fixed_to_date))}'>{card_data.fixed_to_date}</font></b>",
                value_style,
            )
        ],
        [Paragraph("Vulnerabilities<br/>Fixed to Date", label_style)],
    ]

    left_table = Table(left_data, colWidths=[2.6 * inch])
    left_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), light_blue),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )

    return left_table


def _create_right_panel(card_data, label_style, value_style):
    """Create right panel with HIGH LEVEL FINDINGS and 2x2 metric grid.

    Args:
        card_data: Report card data
        label_style: Style for labels
        value_style: Style for values

    Returns:
        Table representing right panel
    """
    # Header style for "HIGH LEVEL FINDINGS"
    header_style = ParagraphStyle(
        name="FindingsHeader",
        fontName="FranklinGothic-Bold",
        fontSize=10,
        textColor=colors.white,
        alignment=1,
        backColor=colors.HexColor("#B8D4E8"),
    )

    # Get colors for each metric
    total_vulns_color = _get_color(card_data.total_vulns > 0)
    new_vulns_color = _get_color(card_data.new_vulns > 0)
    reopened_color = _get_color(card_data.reopened > 0)
    sensitive_color = _get_color(card_data.sensitive > 0)

    # 2x2 grid of metrics
    metrics_grid = [
        [
            Paragraph(
                f"<b><font color='{_get_metric_hex(total_vulns_color)}'>{card_data.total_vulns}</font></b>",
                value_style,
            ),
            Paragraph(
                f"<b><font color='{_get_metric_hex(new_vulns_color)}'>{card_data.new_vulns}</font></b>",
                value_style,
            ),
        ],
        [
            Paragraph("ACTIVE VULNERABILITIES", label_style),
            Paragraph("NEW VULNERABILITIES", label_style),
        ],
        [Spacer(1, 0.08 * inch), Spacer(1, 0.08 * inch)],
        [
            Paragraph(
                f"<b><font color='{_get_metric_hex(reopened_color)}'>{card_data.reopened}</font></b>",
                value_style,
            ),
            Paragraph(
                f"<b><font color='{_get_metric_hex(sensitive_color)}'>{card_data.sensitive}</font></b>",
                value_style,
            ),
        ],
        [
            Paragraph("REOPENED VULNERABILITIES", label_style),
            Paragraph("SENSITIVE CONTENT", label_style),
        ],
    ]

    right_data = [
        [Paragraph("HIGH LEVEL FINDINGS", header_style)],
        [Spacer(1, 0.1 * inch)],
    ] + [[Paragraph("", label_style)] for _ in range(len(metrics_grid))]

    # Actually, let's restructure this more simply
    right_data = [
        [
            Paragraph("HIGH LEVEL FINDINGS", header_style),
        ],
        [Spacer(1, 0.08 * inch)],
        [
            Paragraph(
                f"<b><font color='{_get_metric_hex(total_vulns_color)}'>{card_data.total_vulns}</font></b><br/>"
                f"<font size=8>ACTIVE VULNERABILITIES</font>",
                value_style,
            ),
            Paragraph(
                f"<b><font color='{_get_metric_hex(new_vulns_color)}'>{card_data.new_vulns}</font></b><br/>"
                f"<font size=8>NEW VULNERABILITIES</font>",
                value_style,
            ),
        ],
        [Spacer(1, 0.08 * inch), Spacer(1, 0.08 * inch)],
        [
            Paragraph(
                f"<b><font color='{_get_metric_hex(reopened_color)}'>{card_data.reopened}</font></b><br/>"
                f"<font size=8>REOPENED VULNERABILITIES</font>",
                value_style,
            ),
            Paragraph(
                f"<b><font color='{_get_metric_hex(sensitive_color)}'>{card_data.sensitive}</font></b><br/>"
                f"<font size=8>SENSITIVE CONTENT</font>",
                value_style,
            ),
        ],
    ]

    right_table = Table(right_data, colWidths=[2.1 * inch, 2.1 * inch])
    right_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#B8D4E8")),
                ("BACKGROUND", (0, 1), (-1, -1), colors.white),
                # Remove internal grid lines - only outer borders
                ("LINEBELOW", (0, 0), (-1, 0), 1, colors.black),
                ("LINEABOVE", (0, 1), (-1, 1), 0.5, colors.grey),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )

    return right_table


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


def _get_metric_hex(color_obj) -> str:
    """Convert ReportLab color to hex string with #.

    Args:
        color_obj: ReportLab color object

    Returns:
        Hex color string (e.g., "#5e9732")
    """
    # Handle HexColor
    if hasattr(color_obj, "hexValue"):
        return f"#{color_obj.hexValue()}"

    # Handle CMYKColor - convert to RGB first
    if hasattr(color_obj, "cyan"):
        rgb = color_obj.rgb()
        # rgb() returns a tuple (r, g, b) with values 0-1
        if isinstance(rgb, tuple):
            r = int(rgb[0] * 255)
            g = int(rgb[1] * 255)
            b = int(rgb[2] * 255)
            return f"#{r:02x}{g:02x}{b:02x}"
        # Or it might return a Color object
        else:
            r = int(rgb.red * 255)
            g = int(rgb.green * 255)
            b = int(rgb.blue * 255)
            return f"#{r:02x}{g:02x}{b:02x}"

    # Fallback
    return "#000000"


# Severity level colors (from legacy reference)
SEVERITY_COLORS = {
    "minimal": colors.HexColor("#FFFF00"),      # Bright yellow
    "medium": colors.HexColor("#FFA500"),       # Orange
    "serious": colors.HexColor("#FF8888"),      # Coral/salmon
    "critical": colors.HexColor("#FF5050"),     # Red
    "urgent": colors.HexColor("#CC0000"),       # Dark red
}

SEVERITY_LABELS = ["Minimal", "Medium", "Serious", "Critical", "Urgent"]


def _create_severity_table(severity_data: SeverityData) -> Table:
    """Create the Vulnerabilities: Age and Severity table.

    Args:
        severity_data: Severity breakdown data

    Returns:
        ReportLab Table with counts and max ages per severity level
    """
    # Header style (white text on severity color)
    header_style = ParagraphStyle(
        name="SeverityHeader",
        fontName="FranklinGothic-Bold",
        fontSize=10,
        textColor=colors.white,
        alignment=1,  # Center
    )

    # Cell style (centered, 10pt)
    cell_style = ParagraphStyle(
        name="SeverityCell",
        fontName="FranklinGothic",
        fontSize=9,
        textColor=gen.TABLE_TEXT,
        alignment=1,  # Center
    )

    # Label style (left-aligned, gray)
    label_style = ParagraphStyle(
        name="SeverityLabel",
        fontName="FranklinGothic",
        fontSize=10,
        textColor=colors.grey,
        alignment=0,  # Left
    )

    # Build table data: 3 rows × 6 cols
    # Row 1: ["", "Minimal", "Medium", "Serious", "Critical", "Urgent"]
    # Row 2: ["Total", count1, count2, count3, count4, count5]
    # Row 3: ["Max Age (Days)", age1, age2, age3, age4, age5]

    severity_counts = [
        severity_data.level1_count,
        severity_data.level2_count,
        severity_data.level3_count,
        severity_data.level4_count,
        severity_data.level5_count,
    ]

    severity_ages = [
        severity_data.level1_max_age_days,
        severity_data.level2_max_age_days,
        severity_data.level3_max_age_days,
        severity_data.level4_max_age_days,
        severity_data.level5_max_age_days,
    ]

    table_data = [
        # Header row
        [
            Paragraph("", label_style),
            Paragraph(SEVERITY_LABELS[0], header_style),
            Paragraph(SEVERITY_LABELS[1], header_style),
            Paragraph(SEVERITY_LABELS[2], header_style),
            Paragraph(SEVERITY_LABELS[3], header_style),
            Paragraph(SEVERITY_LABELS[4], header_style),
        ],
        # Count row
        [
            Paragraph("Total", label_style),
            Paragraph(str(severity_counts[0]), cell_style),
            Paragraph(str(severity_counts[1]), cell_style),
            Paragraph(str(severity_counts[2]), cell_style),
            Paragraph(str(severity_counts[3]), cell_style),
            Paragraph(str(severity_counts[4]), cell_style),
        ],
        # Max age row
        [
            Paragraph("Max Age (Days)", label_style),
            Paragraph(str(severity_ages[0]), cell_style),
            Paragraph(str(severity_ages[1]), cell_style),
            Paragraph(str(severity_ages[2]), cell_style),
            Paragraph(str(severity_ages[3]), cell_style),
            Paragraph(str(severity_ages[4]), cell_style),
        ],
    ]

    severity_table = Table(table_data, colWidths=[1.2 * inch, 1.1 * inch, 1.1 * inch, 1.1 * inch, 1.1 * inch, 1.1 * inch])

    severity_table.setStyle(
        TableStyle(
            [
                # Header row: severity colors on white
                ("BACKGROUND", (0, 0), (0, 0), colors.white),
                ("BACKGROUND", (1, 0), (1, 0), SEVERITY_COLORS["minimal"]),
                ("BACKGROUND", (2, 0), (2, 0), SEVERITY_COLORS["medium"]),
                ("BACKGROUND", (3, 0), (3, 0), SEVERITY_COLORS["serious"]),
                ("BACKGROUND", (4, 0), (4, 0), SEVERITY_COLORS["critical"]),
                ("BACKGROUND", (5, 0), (5, 0), SEVERITY_COLORS["urgent"]),
                # Data rows: light gray background
                ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#F5F5F5")),
                # Cell padding and alignment
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                # Borders: perimeter and row separators only
                ("LINEABOVE", (0, 0), (-1, 0), 1, colors.black),  # Top border
                ("LINEBELOW", (0, 0), (-1, 0), 1, colors.black),  # Header separator
                ("LINEBELOW", (0, -1), (-1, -1), 1, colors.black),  # Bottom border
                ("LINELEFT", (0, 0), (0, -1), 1, colors.black),  # Left border
                ("LINERIGHT", (-1, 0), (-1, -1), 1, colors.black),  # Right border
                # Row separators (between rows)
                ("LINEBELOW", (0, 1), (-1, 1), 0.5, colors.grey),
            ]
        )
    )

    return severity_table


def _create_owasp_table(owasp_breakdown: list[OWASPCategoryBreakdown]) -> Table:
    """Create the Vulnerabilities: OWASP Top 10 table.

    Args:
        owasp_breakdown: List of OWASP category breakdowns

    Returns:
        ReportLab Table with OWASP categories and severity distribution
    """
    # Header style
    header_style = ParagraphStyle(
        name="OWASPHeader",
        fontName="FranklinGothic-Bold",
        fontSize=9,
        textColor=colors.white,
        alignment=1,  # Center
    )

    # Cell style
    cell_style = ParagraphStyle(
        name="OWASPCell",
        fontName="FranklinGothic",
        fontSize=8,
        textColor=gen.TABLE_TEXT,
        alignment=1,  # Center
    )

    # Category name style (left-aligned)
    category_style = ParagraphStyle(
        name="OWASPCategory",
        fontName="FranklinGothic",
        fontSize=8,
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left
    )

    # Build table data
    table_data = [
        # Header row
        [
            Paragraph("OWASP Category", header_style),
            Paragraph("Level 1", header_style),
            Paragraph("Level 2", header_style),
            Paragraph("Level 3", header_style),
            Paragraph("Level 4", header_style),
            Paragraph("Level 5", header_style),
        ]
    ]

    # Add data rows for each OWASP category
    for category in owasp_breakdown:
        table_data.append(
            [
                Paragraph(f"{category.code}: {category.name}", category_style),
                Paragraph(str(category.level1_count), cell_style),
                Paragraph(str(category.level2_count), cell_style),
                Paragraph(str(category.level3_count), cell_style),
                Paragraph(str(category.level4_count), cell_style),
                Paragraph(str(category.level5_count), cell_style),
            ]
        )

    owasp_table = Table(table_data, colWidths=[2.5 * inch, 0.9 * inch, 0.9 * inch, 0.9 * inch, 0.9 * inch, 0.9 * inch])

    owasp_table.setStyle(
        TableStyle(
            [
                # Header row: dark blue background
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#123360")),
                # Alternating row colors
                ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#F5F5F5")),
                # Cell padding and alignment
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("ALIGN", (1, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                # Borders: perimeter only, no internal grid
                ("LINEABOVE", (0, 0), (-1, 0), 1, colors.black),  # Top border
                ("LINEBELOW", (0, 0), (-1, 0), 1, colors.black),  # Header separator
                ("LINEBELOW", (0, -1), (-1, -1), 1, colors.black),  # Bottom border
                ("LINELEFT", (0, 0), (0, -1), 1, colors.black),  # Left border
                ("LINERIGHT", (-1, 0), (-1, -1), 1, colors.black),  # Right border
                # Row separators
                ("LINEBELOW", (0, 1), (-1, -2), 0.5, colors.grey),
            ]
        )
    )

    return owasp_table
