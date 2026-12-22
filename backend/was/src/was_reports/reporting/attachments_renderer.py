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

    Lists all embedded attachments with descriptions.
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
        fontSize=styles.FONT_SIZE_LARGE,
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left alignment
        spaceAfter=12,
    )

    # Style for introductory text
    intro_style = ParagraphStyle(
        name="AttachmentsIntro",
        fontName="FranklinGothic",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=4,  # Justified
        spaceAfter=12,
        leading=14,
    )

    # Style for attachment item labels
    item_label_style = ParagraphStyle(
        name="AttachmentItemLabel",
        fontName="FranklinGothic-Bold",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left
        spaceAfter=4,
    )

    # Style for attachment descriptions
    item_desc_style = ParagraphStyle(
        name="AttachmentItemDesc",
        fontName="FranklinGothic",
        fontSize=styles.FONT_SIZE_BASE,
        textColor=gen.TABLE_TEXT,
        alignment=0,  # Left
        spaceAfter=8,
        leftIndent=0.25 * inch,
        leading=12,
    )

    # Add spacing at top
    story.append(Spacer(1, 0.3 * inch))

    # Attachments heading
    attachments_heading = Paragraph("Attachments", heading_style)
    story.append(attachments_heading)
    story.append(Spacer(1, 0.2 * inch))

    # Introduction text
    intro_text = (
        "This report contains the following data files and documents. "
        "To access embedded files in your PDF reader:"
        "<br/>"
        "<br/>"
        "1. Use a dedicated PDF reader (Adobe Acrobat Reader, etc.)"
        "<br/>"
        "2. Look for the attachment/paperclip icon to view embedded files"
        "<br/>"
        "3. Double-click a file name or icon to extract and open the attachment"
    )
    intro_para = Paragraph(intro_text, intro_style)
    story.append(intro_para)
    story.append(Spacer(1, 0.3 * inch))

    # Render each attachment
    attachment_count = 0

    # Render required CSV attachments
    for idx, attachment in enumerate(model.attachments, start=1):
        attachment_count += 1
        story.append(Spacer(1, 0.1 * inch))

        # Attachment item with number and title
        item_label = Paragraph(
            f"📎 {idx}. {attachment.title}",
            item_label_style,
        )
        story.append(item_label)

        # File name
        filename_text = f"<b>File:</b> {attachment.filename}"
        filename_para = Paragraph(filename_text, item_desc_style)
        story.append(filename_para)

        # Description
        if attachment.description:
            desc_text = f"<b>Contents:</b> {attachment.description}"
            desc_para = Paragraph(desc_text, item_desc_style)
            story.append(desc_para)

    # Render conditional Details PDF
    if model.detail_pdf:
        attachment_count += 1
        story.append(Spacer(1, 0.1 * inch))

        detail_label = Paragraph(
            f"📎 {attachment_count}. {model.detail_pdf.title}",
            item_label_style,
        )
        story.append(detail_label)

        # File name
        detail_filename = f"<b>File:</b> {model.detail_pdf.filename}"
        detail_filename_para = Paragraph(detail_filename, item_desc_style)
        story.append(detail_filename_para)

        # Description
        if model.detail_pdf.description:
            detail_desc = f"<b>Contents:</b> {model.detail_pdf.description}"
            detail_desc_para = Paragraph(detail_desc, item_desc_style)
            story.append(detail_desc_para)

        note_text = "<i>(This report qualifies for the Details PDF because fewer than 35 web applications were scanned.)</i>"
        note_para = Paragraph(note_text, item_desc_style)
        story.append(note_para)

    # Add summary table
    story.append(Spacer(1, 0.3 * inch))

    summary_data = [
        ["Total Attachments", str(attachment_count)],
        ["CSV Files", str(len(model.attachments))],
        ["PDF Files", f"1{' (+ 1 Details)' if model.detail_pdf else ''}"],
    ]

    summary_table = Table(
        summary_data,
        colWidths=[2.5 * inch, 1.5 * inch],
    )

    summary_style = TableStyle(
        [
            ("BACKGROUND", (0, 0), (0, -1), colors.lightgrey),
            ("BACKGROUND", (1, 0), (1, -1), colors.white),
            ("TEXTCOLOR", (0, 0), (-1, -1), gen.TABLE_TEXT),
            ("ALIGN", (0, 0), (-1, -1), "LEFT"),
            ("FONTNAME", (0, 0), (0, -1), "FranklinGothic-Bold"),
            ("FONTNAME", (1, 0), (1, -1), "FranklinGothic"),
            ("FONTSIZE", (0, 0), (-1, -1), styles.FONT_SIZE_BASE),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]
    )

    summary_table.setStyle(summary_style)
    story.append(summary_table)

    # Add footer note
    story.append(Spacer(1, 0.2 * inch))
    footer_text = (
        "<b>Note:</b> File embedding is handled transparently by the PDF reader. "
        "Files will be encrypted along with the report using the stakeholder password."
    )
    footer_para = Paragraph(footer_text, item_desc_style)
    story.append(footer_para)

    # Add spacing at bottom
    story.append(Spacer(1, 0.3 * inch))
