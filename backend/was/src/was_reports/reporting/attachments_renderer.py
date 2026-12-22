"""Attachments section renderer for WAS reports."""

# Third-Party Libraries
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, Spacer, Table, TableStyle
from was_reports.reporting import report_styles as styles
from was_reports.reporting import reportlab_generator as gen
from was_reports.reporting.report_model import WasReportModel


def render_attachments_section(story: list, model: WasReportModel) -> None:
    """
    Render the attachments section with file metadata.

    Lists all embedded attachments with descriptions in compact format.
    Note: Actual file embedding is handled in Phase 5b via post-processing.

    Args:
        story: Platypus story list to append elements to
        model: WasReportModel with attachment data
    """
    # Third-Party Libraries
    from reportlab.platypus import NextPageTemplate, PageBreak

    # Ensure attachments is on its own page
    story.append(NextPageTemplate("ContentPage"))
    story.append(PageBreak())

    # Style for section heading
    heading_style = ParagraphStyle(
        name="AttachmentsHeading",
        fontName="FranklinGothic-Bold",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=0,
        spaceAfter=8,
    )

    # Style for introductory text
    intro_style = ParagraphStyle(
        name="AttachmentsIntro",
        fontName="FranklinGothic",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=4,  # Justified
        spaceAfter=8,
        leading=11,
    )

    # Style for attachment item labels (title)
    item_label_style = ParagraphStyle(
        name="AttachmentItemLabel",
        fontName="FranklinGothic-Bold",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=0,
        spaceAfter=2,
    )

    # Style for attachment descriptions and filenames
    item_text_style = ParagraphStyle(
        name="AttachmentItemText",
        fontName="FranklinGothic",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=0,
        spaceAfter=6,
        leading=11,
    )

    # Minimal top spacing
    story.append(Spacer(1, 0.1 * inch))

    # Attachments heading with TOC anchor
    attachments_heading = Paragraph(
        '<a name="section-attachments"/>Attachments', heading_style
    )
    story.append(attachments_heading)
    story.append(Spacer(1, 0.08 * inch))

    # Introduction text - match legacy verbiage exactly
    intro_text = (
        "Below are the relevant attachments that provide additional technical details and a more in-depth view of your "
        "vulnerability findings.<br/><br/>"
        "To access the attachments embedded within the report, <b>open the report with a dedicated PDF reader</b> "
        "(such as Adobe Acrobat) and use the <b>Attachments panel</b> to view and download the files."
    )
    intro_para = Paragraph(intro_text, intro_style)
    story.append(intro_para)
    story.append(Spacer(1, 0.08 * inch))

    # Render each attachment
    attachment_count = 0

    # Render required CSV attachments
    for idx, attachment in enumerate(model.attachments, start=1):
        attachment_count += 1

        # Attachment item with number and title
        item_label = Paragraph(
            f"<b>Attachment {idx}: {attachment.title}</b>",
            item_label_style,
        )
        story.append(item_label)

        # Description
        if attachment.description:
            desc_para = Paragraph(attachment.description, item_text_style)
            story.append(desc_para)

        # File name (as hyperlink-style blue text)
        filename_para = Paragraph(
            f"<font color='blue'>{attachment.filename}</font>",
            item_text_style,
        )
        story.append(filename_para)

        # Add spacing between attachments
        story.append(Spacer(1, 0.15 * inch))

    # Render conditional Details PDF
    if model.detail_pdf:
        attachment_count += 1

        detail_label = Paragraph(
            f"<b>Attachment {attachment_count}: {model.detail_pdf.title}</b>",
            item_label_style,
        )
        story.append(detail_label)

        # Description
        if model.detail_pdf.description:
            detail_desc = Paragraph(model.detail_pdf.description, item_text_style)
            story.append(detail_desc)

        # File name
        detail_filename = Paragraph(
            f"<font color='blue'>{model.detail_pdf.filename}</font>",
            item_text_style,
        )
        story.append(detail_filename)
