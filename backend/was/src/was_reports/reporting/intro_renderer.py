"""Introduction and how-to-use sections renderer for WAS reports."""

# Third-Party Libraries
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import NextPageTemplate, PageBreak, Paragraph, Spacer
from reportlab.platypus.tableofcontents import TableOfContents
from was_reports.reporting import report_styles as styles
from was_reports.reporting import reportlab_generator as gen
from was_reports.reporting.report_model import WasReportModel


def render_intro_section(story: list, model: WasReportModel) -> None:
    """
    Render the introduction and how-to-use sections.

    Adds descriptive text, numbered instructions, and contact information.

    Args:
        story: Platypus story list to append elements to
        model: WasReportModel with report data
    """
    # Ensure we're on the ContentPage template
    story.append(NextPageTemplate("ContentPage"))

    # Style for section headings
    heading_style = ParagraphStyle(
        name="IntroHeading",
        fontName="FranklinGothic-Bold",
        fontSize=styles.FONT_SIZE_LARGE,
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left alignment
        spaceAfter=12,
    )

    # Style for body text
    body_style = ParagraphStyle(
        name="IntroBody",
        fontName="FranklinGothic",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=4,  # Justified
        spaceAfter=12,
        leading=14,
    )

    # Style for list items
    list_style = ParagraphStyle(
        name="IntroListItem",
        fontName="FranklinGothic",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=4,  # Justified
        spaceAfter=10,
        leftIndent=0.5 * inch,
        leading=14,
    )

    # Add spacing at top
    story.append(Spacer(1, 0.3 * inch))

    # Introduction heading
    intro_heading = Paragraph("Introduction", heading_style)
    story.append(intro_heading)
    story.append(Spacer(1, 0.2 * inch))

    # Introduction body text
    intro_text = (
        "The Cybersecurity and Infrastructure Security Agency (CISA) provides web application scanning "
        "services as part of the CyHy program. This report contains vulnerability findings discovered during "
        "scanning of your web applications. The vulnerabilities are categorized using the "
        '<a href="https://owasp.org/www-project-top-ten/" color="blue">OWASP Top Ten</a> '
        "framework, which identifies the most critical web application security risks."
    )
    intro_para = Paragraph(intro_text, body_style)
    story.append(intro_para)
    story.append(Spacer(1, 0.3 * inch))

    # How to Use section heading
    howtouse_heading = Paragraph("How to Use This Report", heading_style)
    story.append(howtouse_heading)
    story.append(Spacer(1, 0.2 * inch))

    # How to Use list items
    howtouse_items = [
        (
            "1. Review the Report Card: "
            "The Report Card provides an executive summary of your vulnerability posture, "
            "including counts of critical findings and historical trends."
        ),
        (
            "2. Review the Attachments: "
            "Detailed findings are provided in CSV attachments. Use a dedicated PDF reader to access "
            "these files. Scan data includes vulnerability details, affected URLs, and remediation guidance."
        ),
        (
            "3. Need Help? "
            "For questions or assistance, contact CISA at "
            '<a href="mailto:vulnerability@mail.cisa.dhs.gov" color="blue">vulnerability@mail.cisa.dhs.gov</a>. '
            "Additional resources are available at "
            '<a href="https://rules.ncats.cyber.dhs.gov/was.txt" color="blue">CISA\'s WAS source IPs</a>.'
        ),
    ]

    for item_text in howtouse_items:
        item_para = Paragraph(item_text, list_style)
        story.append(item_para)
        story.append(Spacer(1, 0.15 * inch))

    # Add spacing before next section
    story.append(Spacer(1, 0.5 * inch))
