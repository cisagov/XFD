"""Cover page renderer for WAS reports."""

# Third-Party Libraries
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm, inch
from reportlab.platypus import NextPageTemplate, PageBreak, Paragraph, Spacer
from was_reports.reporting import report_styles as styles
from was_reports.reporting import reportlab_generator as gen
from was_reports.reporting.report_model import WasReportModel


def render_cover_page(story: list, model: WasReportModel) -> None:
    """
    Render the cover page content.

    Adds organization name and report date to the story at fixed positions.

    Args:
        story: Platypus story list to append elements to
        model: WasReportModel with cover page data
    """
    cover_data = model.cover

    # Style for cover page text (DHS Blue, Franklin Gothic, large font)
    # Note: Use "FranklinGothic" (registered name) for Platypus text
    cover_style = ParagraphStyle(
        name="CoverText",
        fontName="FranklinGothic",  # Registered font name
        fontSize=styles.FONT_SIZE_LARGE,
        textColor=gen.DHS_BLUE,
        alignment=1,  # Center alignment
        spaceAfter=12,
    )

    # Style for report date (smaller, still DHS Blue)
    date_style = ParagraphStyle(
        name="CoverDate",
        fontName="FranklinGothic",  # Registered font name
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.DHS_BLUE,
        alignment=1,  # Center alignment
    )

    # Ensure we're on the CoverPage template
    story.append(NextPageTemplate("CoverPage"))

    # Add spacing to position content
    # Cover page geometry: top margin = 18cm, reduced spacing to keep on page 1
    story.append(Spacer(1, 1.5 * inch))

    # Add organization name with dynamic width
    org_name_para = Paragraph(cover_data.org_name, cover_style)
    story.append(org_name_para)

    # Add spacing between org name and date
    story.append(Spacer(1, 0.3 * inch))

    # Add report generation date
    date_para = Paragraph(cover_data.report_date, date_style)
    story.append(date_para)

    # Add page break to move to next page (TOCPage)
    story.append(NextPageTemplate("TOCPage"))
    story.append(PageBreak())
