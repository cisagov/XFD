"""Table of Contents renderer for WAS reports."""

# Standard Python Libraries
from pathlib import Path

# Third-Party Libraries
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    Image,
    NextPageTemplate,
    PageBreak,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.tableofcontents import TableOfContents
from was_reports.reporting import report_styles as styles
from was_reports.reporting import reportlab_generator as gen
from was_reports.reporting.report_model import WasReportModel

# TOC entries: (title, internal_anchor_name)
# Anchors must match the names used in section headings
TOC_ENTRIES = [
    ("Introduction", "section-introduction"),
    ("How to Use this Report", "section-how-to-use"),
    ("Methodology", "section-methodology"),
    ("Report Card", "section-report-card"),
    ("Attachments", "section-attachments"),
]


def render_toc_page(
    story: list, model: WasReportModel, asset_directory: Path = None
) -> None:
    """
    Render the table of contents page.

    Adds auto-generated TOC entries with section links and page numbers.

    Args:
        story: Platypus story list to append elements to
        model: WasReportModel with report data
        asset_directory: Path to assets directory for logo file
    """
    # Ensure we're on the TOCPage template
    story.append(NextPageTemplate("TOCPage"))

    # Note: CISA logo is drawn on canvas via _on_toc_page callback in reportlab_generator
    # for absolute positioning at top-left corner (not constrained by frame margins)

    # Style for TOC title (much larger than standard)
    toc_title_style = ParagraphStyle(
        name="TOCTitle",
        fontName="FranklinGothic-Bold",
        fontSize=32,  # Larger than FONT_SIZE_HUGE (25)
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left alignment
        spaceAfter=24,
    )

    # Style for TOC entries (using table for alignment with page numbers)
    toc_entry_style = ParagraphStyle(
        name="TOCEntry",
        fontName="FranklinGothic",
        fontSize=14,  # Larger than base (11)
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left alignment
        spaceAfter=0,
    )

    toc_page_style = ParagraphStyle(
        name="TOCPageNum",
        fontName="FranklinGothic",
        fontSize=14,  # Match entry font size
        textColor=gen.TABLE_TEXT,
        alignment=2,  # Right alignment
        spaceAfter=0,
    )

    # Add TOC title (with extra top spacing to account for 1.0" logo drawn on canvas)
    story.append(Spacer(1, 1.6 * inch))
    toc_title = Paragraph("Table of Contents", toc_title_style)
    story.append(toc_title)

    # Add spacing after title
    story.append(Spacer(1, 0.3 * inch))

    # Note: Static page numbers below are based on standard report layout
    # (Cover=1, TOC=2, then content sections). These may shift if content grows.
    # TODO: If layout changes frequently, consider post-processing PDF to calculate
    # actual page numbers or use a two-pass rendering approach.

    # Page numbers for each section (starting from page 3)
    section_pages = {
        "Introduction": 3,
        "How to Use this Report": 3,
        "Methodology": 4,
        "Report Card": 5,
        "Attachments": 6,
    }

    # Create TOC entries as a table for proper alignment with page numbers
    toc_data = []
    for entry_title, entry_anchor in TOC_ENTRIES:
        page_num = section_pages.get(entry_title, "")
        toc_data.append(
            [
                Paragraph(entry_title, toc_entry_style),
                Paragraph(str(page_num), toc_page_style),
            ]
        )

    # Create table with TOC entries
    toc_table = Table(
        toc_data,
        colWidths=[5.0 * inch, 0.75 * inch],
    )
    toc_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (0, -1), 0.25 * inch),
                ("RIGHTPADDING", (1, 0), (1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0.1 * inch),
                ("TOPPADDING", (0, 0), (-1, -1), 0.1 * inch),
            ]
        )
    )
    story.append(toc_table)

    # Add spacing before page break
    story.append(Spacer(1, 0.5 * inch))

    # Add page break to move to next section
    story.append(NextPageTemplate("ContentPage"))
    story.append(PageBreak())
