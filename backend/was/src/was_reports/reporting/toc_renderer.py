"""Table of Contents renderer for WAS reports."""

# Third-Party Libraries
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import NextPageTemplate, PageBreak, Paragraph, Spacer
from was_reports.reporting import report_styles as styles
from was_reports.reporting import reportlab_generator as gen
from was_reports.reporting.report_model import WasReportModel

# TOC entries: (title, internal_anchor_name)
TOC_ENTRIES = [
    ("How to Use this Report", "section-how-to-use"),
    ("Methodology", "section-methodology"),
    ("Report Card", "section-report-card"),
    ("Attachments", "section-attachments"),
]


def render_toc_page(story: list, model: WasReportModel) -> None:
    """
    Render the table of contents page.

    Adds auto-generated TOC entries with section links.

    Args:
        story: Platypus story list to append elements to
        model: WasReportModel with report data
    """
    # Ensure we're on the TOCPage template
    story.append(NextPageTemplate("TOCPage"))

    # Style for TOC title
    toc_title_style = ParagraphStyle(
        name="TOCTitle",
        fontName="FranklinGothic-Bold",
        fontSize=styles.FONT_SIZE_HUGE,
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left alignment
        spaceAfter=24,
    )

    # Style for TOC entries
    toc_entry_style = ParagraphStyle(
        name="TOCEntry",
        fontName="FranklinGothic",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left alignment
        spaceAfter=12,
        leftIndent=0.25 * inch,
    )

    # Add TOC title
    story.append(Spacer(1, 0.5 * inch))
    toc_title = Paragraph("Table of Contents", toc_title_style)
    story.append(toc_title)

    # Add spacing after title
    story.append(Spacer(1, 0.5 * inch))

    # Add TOC entries
    for entry_title, entry_anchor in TOC_ENTRIES:
        # Create entry with leading dots (simple version)
        # Format: "Entry Title .......................... Page #"
        # For now, we'll use a simplified format without page numbers
        # Full TOC with page numbers requires post-processing
        entry_para = Paragraph(entry_title, toc_entry_style)
        story.append(entry_para)
        story.append(Spacer(1, 0.1 * inch))

    # Add spacing before page break
    story.append(Spacer(1, 0.5 * inch))

    # Add page break to move to next section
    story.append(NextPageTemplate("ContentPage"))
    story.append(PageBreak())
