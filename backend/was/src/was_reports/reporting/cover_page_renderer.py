"""Generate cover page by overlaying text on background PDF."""

# Standard Python Libraries
import logging
from io import BytesIO
from pathlib import Path

# Third-Party Libraries
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas
from pikepdf import Pdf

from was_reports.reporting.report_model import CoverPageData
from was_reports.reporting import reportlab_generator as gen
from was_reports.reporting import report_styles as styles

logger = logging.getLogger(__name__)

# Positioning constants
# Overlay text positioned below the embedded title with proper spacing
# offset right from title start for optimal alignment
ORG_NAME_X = 1.0 * inch   # Right offset from title start
ORG_NAME_Y = 3.8 * inch   # Below title with clear separation
REPORT_DATE_Y = ORG_NAME_Y - 30
PAGE_NUMBER_X = 8.5 * inch - styles.MARGIN_RIGHT_IN * inch
PAGE_NUMBER_Y = 0.5 * inch
FONT_NAME = "FranklinGothic"


def generate_cover_page(cover_data: CoverPageData, asset_dir: Path) -> bytes:
    """
    Generate cover page by overlaying text on background PDF.

    Args:
        cover_data: Cover page data (org name, date, name width)
        asset_dir: Path to assets directory containing coverpage.pdf

    Returns:
        PDF bytes containing the cover page with overlay

    Raises:
        FileNotFoundError: If background PDF not found
    """
    coverpage_path = asset_dir / "coverpage.pdf"
    if not coverpage_path.exists():
        raise FileNotFoundError(f"Cover page background not found: {coverpage_path}")

    try:
        gen.register_fonts(asset_dir)

        # Create ReportLab canvas overlay
        overlay_buffer = BytesIO()
        c = canvas.Canvas(overlay_buffer, pagesize=letter)
        c.setFont(FONT_NAME, 24)
        c.setFillColor(gen.DHS_BLUE)
        c.drawString(ORG_NAME_X, ORG_NAME_Y, cover_data.org_name)

        c.setFont(FONT_NAME, 12)
        c.drawString(ORG_NAME_X, REPORT_DATE_Y, cover_data.report_date)

        c.setFont(FONT_NAME, styles.FONT_SIZE_BASE)
        c.drawRightString(PAGE_NUMBER_X, PAGE_NUMBER_Y, "1")

        c.save()
        overlay_buffer.seek(0)

        # Merge PDFs using pikepdf
        bg_pdf = Pdf.open(str(coverpage_path))
        overlay_pdf = Pdf.open(overlay_buffer)

        bg_page = bg_pdf.pages[0]
        overlay_page = overlay_pdf.pages[0]

        # Use background PDF as result (keeps its structure and properties)
        result_pdf = bg_pdf
        result_page = result_pdf.pages[0]

        # Read content streams
        bg_contents = bg_page.Contents.read_bytes()
        overlay_contents = overlay_page.Contents.read_bytes()

        # Combine: background first (renders at bottom), then overlay on top
        combined_contents = bg_contents + overlay_contents

        # Update result page with combined content
        result_page.Contents = result_pdf.make_stream(combined_contents)

        # Save result
        result_buffer = BytesIO()
        result_pdf.save(result_buffer)
        result_buffer.seek(0)

        logger.info("Generated cover page with text overlay")
        return result_buffer.read()

    except Exception as e:
        logger.error("Failed to generate cover page with overlay: %s", e)
        logger.warning("Returning background PDF without text overlay")
        return coverpage_path.read_bytes()


def prepend_cover_page_to_pdf(cover_page_bytes: bytes, pdf_path: Path) -> Path:
    """
    Prepend a cover page to the beginning of a PDF.

    Modifies the PDF in-place.

    Args:
        cover_page_bytes: PDF bytes of the cover page
        pdf_path: Path to the main PDF to modify

    Returns:
        Path to the modified PDF

    Raises:
        FileNotFoundError: If PDF file not found
    """
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    try:
        # Merge using pikepdf pages interface
        cover_pdf = Pdf.open(BytesIO(cover_page_bytes))
        main_pdf = Pdf.open(str(pdf_path), allow_overwriting_input=True)

        # Insert cover page at beginning
        main_pdf.pages.insert(0, cover_pdf.pages[0])

        # Save modified PDF back to original path
        main_pdf.save()

        logger.info("Prepended cover page to: %s", pdf_path)
        return pdf_path

    except Exception as e:
        logger.error("Failed to prepend cover page: %s", e)
        raise
