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
    Placeholder for cover page rendering.

    Note: Cover page background PDF is generated separately via cover_page_renderer
    and prepended to the report in post-processing. This function does not add
    content to the story, allowing TOC and other sections to flow naturally
    starting on page 2.

    Args:
        story: Platypus story list (not modified)
        model: WasReportModel with cover page data (not used)
    """
    # Cover page is prepended in post-processing
    # No content is added to the story here
    pass
