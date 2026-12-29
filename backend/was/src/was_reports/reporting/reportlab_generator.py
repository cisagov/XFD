"""WAS report PDF generation using ReportLab."""

# Standard Python Libraries
import logging
from pathlib import Path
from typing import Any

# Third-Party Libraries
from reportlab.lib.colors import CMYKColor, HexColor
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import cm, inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus.doctemplate import BaseDocTemplate, PageTemplate
from reportlab.platypus.frames import Frame
from was_reports.reporting import report_styles as styles

logger = logging.getLogger(__name__)

PAGE_WIDTH, PAGE_HEIGHT = letter

# --- Color conversions ---

DHS_BLUE = CMYKColor(*styles.DHS_BLUE)
DHS_LIGHT_BLUE = CMYKColor(*styles.DHS_LIGHT_BLUE)
DHS_WHITE = CMYKColor(*styles.DHS_WHITE)
TABLE_HEADER_BG = HexColor(styles.TABLE_HEADER_BG)
TABLE_TEXT = HexColor(styles.TABLE_TEXT)
METRIC_GREEN = HexColor(styles.METRIC_GREEN)
METRIC_RED = HexColor(styles.METRIC_RED)
METRIC_AMBER = HexColor(styles.METRIC_AMBER)


def register_fonts(asset_directory: Path) -> None:
    """Register Franklin Gothic font family with ReportLab."""
    font_dir = asset_directory / "assets" / "fonts"
    for face_name, filename in (
        ("FranklinGothic", styles.FONT_FILES["regular"]),
        ("FranklinGothic-Bold", styles.FONT_FILES["bold"]),
        ("FranklinGothic-Italic", styles.FONT_FILES["italic"]),
        ("FranklinGothic-BoldItalic", styles.FONT_FILES["bold_italic"]),
    ):
        font_path = font_dir / filename
        pdfmetrics.registerFont(TTFont(face_name, str(font_path)))
    pdfmetrics.registerFontFamily(
        "FranklinGothic",
        normal="FranklinGothic",
        bold="FranklinGothic-Bold",
        italic="FranklinGothic-Italic",
        boldItalic="FranklinGothic-BoldItalic",
    )
    logger.info("Registered Franklin Gothic font family from %s", font_dir)


def _draw_pdf_background(canvas, background_path: str) -> None:
    """Draw a full-page PDF background overlay.

    Note: PDF background overlay requires PyPDF or pdfrw post-processing.
    For now, this is a placeholder - backgrounds will be added in phase 4.
    """
    # TODO: Implement PDF background overlay via post-processing in phase 4
    pass


def _draw_page_number(canvas, doc) -> None:
    """Draw the page number footer in dhs-blue, bottom-right.

    Note: Page numbers are offset by 1 to account for prepended cover page.
    ReportLab counts pages starting from 1, but the actual PDF has the cover
    page prepended as page 1, so TOC becomes page 2, etc.
    """
    canvas.saveState()
    canvas.setFillColor(DHS_BLUE)
    canvas.setFont("FranklinGothic", styles.FONT_SIZE_BASE)
    # Add 1 to page number to account for prepended cover page
    page_num = doc.page + 1
    canvas.drawRightString(
        PAGE_WIDTH - styles.MARGIN_RIGHT_IN * inch,
        0.5 * inch,
        str(page_num),
    )
    canvas.restoreState()


def _on_cover_page(canvas, doc) -> None:
    """Render cover page (background overlay deferred to phase 4)."""
    # PDF backgrounds will be added in phase 4 via post-processing
    pass


def _draw_toc_logo(canvas, asset_directory: Path) -> None:
    """Draw CISA logo at top-left corner of TOC page."""
    logo_path = asset_directory / "assets" / "CISA_Logo.png"
    if logo_path.exists():
        # Third-Party Libraries
        from reportlab.platypus import Image as RLImage

        # Draw logo at top-left corner (0.5 inches from edges)
        logo_width = 1.0 * inch
        logo_height = 1.0 * inch
        x = 0.5 * inch
        y = PAGE_HEIGHT - logo_height - 0.5 * inch
        canvas.drawImage(
            str(logo_path),
            x,
            y,
            width=logo_width,
            height=logo_height,
            preserveAspectRatio=True,
        )


def _on_toc_page(canvas, doc) -> None:
    """Render TOC page number and background (overlay deferred to phase 4)."""
    # Draw CISA logo at top-left (requires asset_directory)
    # Note: asset_directory is set in WasDocTemplate during __init__
    if hasattr(doc, "asset_directory"):
        _draw_toc_logo(canvas, doc.asset_directory)
    _draw_page_number(canvas, doc)


def _on_content_page(canvas, doc) -> None:
    """Render page number for standard content pages."""
    _draw_page_number(canvas, doc)


class WasDocTemplate(BaseDocTemplate):
    """Document template for WAS reports with cover, TOC, and content layouts."""

    def __init__(
        self,
        filename: str,
        asset_directory: Path,
        title: str = "WAS Report",
        author: str = "CISA",
        subject: str = "Web Application Security Assessment Report",
        **kwargs,
    ):
        self.asset_directory = asset_directory
        # Add PDF metadata
        kwargs.setdefault("title", title)
        kwargs.setdefault("author", author)
        kwargs.setdefault("subject", subject)
        BaseDocTemplate.__init__(self, filename, **kwargs)
        self.pagesize = letter
        self._build_page_templates()

    def _build_page_templates(self) -> None:
        cover_frame = Frame(
            styles.COVER_MARGIN_LEFT_IN * inch,
            styles.COVER_MARGIN_BOTTOM_IN * inch,
            PAGE_WIDTH
            - (styles.COVER_MARGIN_LEFT_IN + styles.COVER_MARGIN_RIGHT_IN) * inch,
            PAGE_HEIGHT
            - styles.COVER_MARGIN_TOP_CM * cm
            - styles.COVER_MARGIN_BOTTOM_IN * inch,
            id="cover",
        )

        toc_frame = Frame(
            styles.TOC_MARGIN_LEFT_IN * inch,
            styles.TOC_MARGIN_BOTTOM_IN * inch,
            PAGE_WIDTH
            - (styles.TOC_MARGIN_LEFT_IN + styles.TOC_MARGIN_RIGHT_IN) * inch,
            PAGE_HEIGHT
            - styles.TOC_MARGIN_TOP_IN * inch
            - styles.TOC_MARGIN_BOTTOM_IN * inch,
            id="toc",
        )

        content_frame = Frame(
            styles.MARGIN_LEFT_IN * inch,
            styles.MARGIN_BOTTOM_IN * inch,
            PAGE_WIDTH - (styles.MARGIN_LEFT_IN + styles.MARGIN_RIGHT_IN) * inch,
            PAGE_HEIGHT - styles.MARGIN_TOP_IN * inch - styles.MARGIN_BOTTOM_IN * inch,
            id="content",
        )

        self.addPageTemplates(
            [
                PageTemplate(id="CoverPage", frames=cover_frame, onPage=_on_cover_page),
                PageTemplate(id="TOCPage", frames=toc_frame, onPage=_on_toc_page),
                PageTemplate(
                    id="ContentPage", frames=content_frame, onPage=_on_content_page
                ),
            ]
        )


def render_report_pdf(filename: str, model, asset_directory: Path) -> Path:
    """
    Generate a WAS report PDF.

    Args:
        filename: Output PDF filename
        model: WasReportModel with report data
        asset_directory: Path to report resources (fonts, backgrounds, etc.)

    Returns:
        Path to generated PDF file
    """
    # Third-Party Libraries
    from reportlab.platypus import Spacer
    from was_reports.reporting import (
        attachments_renderer,
        cover_renderer,
        intro_renderer,
        methodology_renderer,
        reportcard_renderer,
        toc_renderer,
    )

    # Register fonts
    register_fonts(asset_directory)

    # Create document template with metadata
    doc = WasDocTemplate(
        filename,
        asset_directory,
        title=f"WAS Report - {model.cover.org_name}",
        author="CISA",
        subject=f"Web Application Security Assessment Report for {model.cover.org_name}",
    )

    # Build story with sections
    story: list[Any] = []

    # Cover page
    cover_renderer.render_cover_page(story, model)

    # Table of contents
    toc_renderer.render_toc_page(story, model, asset_directory)

    # Introduction and how-to-use
    intro_renderer.render_intro_section(story, model)

    # Methodology section
    methodology_renderer.render_methodology_section(story, model)

    # Report card with metrics and charts
    reportcard_renderer.render_reportcard_section(story, model, asset_directory)

    # Attachments section
    attachments_renderer.render_attachments_section(story, model)

    # Build PDF
    doc.build(story)

    logger.info("Generated WAS report PDF: %s", filename)
    return Path(filename)
