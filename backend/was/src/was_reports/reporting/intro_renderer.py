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
        spaceAfter=8,
        leading=12,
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
    story.append(Spacer(1, 0.15 * inch))

    # Introduction heading with TOC anchor
    intro_heading = Paragraph(
        '<a name="section-introduction"/>Introduction', heading_style
    )
    story.append(intro_heading)
    story.append(Spacer(1, 0.1 * inch))

    # Introduction body text - paragraph 1
    intro_text_1 = (
        "Welcome to your Cyber Hygiene (CyHy) Web Application Scanning (WAS) report. This document aims to be a "
        "comprehensive monthly snapshot of potential and confirmed detected vulnerabilities on internet-facing web "
        "applications for your organization."
    )
    intro_para_1 = Paragraph(intro_text_1, body_style)
    story.append(intro_para_1)
    story.append(Spacer(1, 0.1 * inch))

    # Introduction body text - paragraph 2
    intro_text_2 = (
        "This service conducts in-depth scans of publicly accessible web applications to uncover vulnerabilities and "
        "misconfigurations that attackers could exploit. This comprehensive evaluation includes, but is not limited to, "
        "the vulnerabilities listed in the "
        '<a href="https://owasp.org/www-project-top-ten/" color="blue">OWASP Top Ten</a>, '
        "which represent the most critical web application security risks. The CyHy WAS service provides both monthly and on-demand reports "
        "to help keep your web applications secure. When used in conjunction with CISA CyHy Vulnerability Scanning (VS), an organization "
        "can gain a comprehensive analysis of their environment."
    )
    intro_para_2 = Paragraph(intro_text_2, body_style)
    story.append(intro_para_2)
    story.append(Spacer(1, 0.15 * inch))

    # How to Use section heading with TOC anchor
    howtouse_heading = Paragraph(
        '<a name="section-how-to-use"/>How to Use This Report', heading_style
    )
    story.append(howtouse_heading)
    story.append(Spacer(1, 0.08 * inch))

    # How to Use list items with detailed sub-bullets
    # Item 1: Review the Report Card
    item1_text = "<b>1. Review the Report Card</b>"
    story.append(Paragraph(item1_text, list_style))
    story.append(Spacer(1, 0.04 * inch))

    item1_bullets = [
        "Quickly assess your overall security posture, including the number and severity of findings.",
        "The age and severity chart provides the maximum age in days for all findings of each severity level.",
        "The OWASP Top 10 graph displays vulnerabilities according to OWASP category and severity.",
    ]

    bullet_style = ParagraphStyle(
        name="IntroBullet",
        fontName="FranklinGothic",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left alignment (not justified to avoid word spacing issues)
        spaceAfter=4,
        leftIndent=1.0 * inch,
        bulletIndent=0.7 * inch,
        leading=11,
    )

    for bullet in item1_bullets:
        bullet_para = Paragraph("• " + bullet, bullet_style)
        story.append(bullet_para)

    story.append(Spacer(1, 0.08 * inch))

    # Item 2: Review the Attachments
    item2_text = "<b>2. Review the Attachments</b>"
    story.append(Paragraph(item2_text, list_style))
    story.append(Spacer(1, 0.04 * inch))

    item2_bullets = [
        "Make sure you are using a dedicated PDF reader.",
        "Each attachment contains explicit scan data, including individual findings and helpful resources for remediation.",
    ]

    for bullet in item2_bullets:
        bullet_para = Paragraph("• " + bullet, bullet_style)
        story.append(bullet_para)

    story.append(Spacer(1, 0.08 * inch))

    # Item 3: Need help?
    item3_text = "<b>3. Need help?</b>"
    story.append(Paragraph(item3_text, list_style))
    story.append(Spacer(1, 0.04 * inch))

    item3_bullets = [
        "We've provided a list of <b>Frequently Asked Questions</b> in the <b>Attachments</b> section for your convenience.",
        "For any account modifications, such as changing POCs, Tech/Distro email addresses, or updating assets in scanning scope:",
        '&nbsp;&nbsp;&nbsp;&nbsp;– Please have a <b>Technical Point of Contact</b> reach out to <a href="mailto:vulnerability@mail.cisa.dhs.gov" color="blue">vulnerability@mail.cisa.dhs.gov</a>.',
        '&nbsp;&nbsp;&nbsp;&nbsp;– Any service or report questions can also be submitted through <a href="mailto:vulnerability@mail.cisa.dhs.gov" color="blue">vulnerability@mail.cisa.dhs.gov</a>.',
        'The CISA source IP addresses for WAS scanning can be found at <a href="https://rules.ncats.cyber.dhs.gov/was.txt" color="blue">https://rules.ncats.cyber.dhs.gov/was.txt</a>.',
    ]

    for bullet in item3_bullets:
        bullet_para = Paragraph("• " + bullet, bullet_style)
        story.append(bullet_para)

    # Add spacing before next section
    story.append(Spacer(1, 0.2 * inch))
