"""Embed files into WAS report PDFs using pikepdf."""

# Standard Python Libraries
import logging
from pathlib import Path

# Third-Party Libraries
from was_reports.reporting.report_model import WasReportModel

logger = logging.getLogger(__name__)


def embed_attachments_in_pdf(pdf_path: Path, model: WasReportModel) -> Path:
    """
    Embed attachment files into a generated PDF.

    Uses pikepdf to add file attachments to the PDF, allowing users to extract
    them from their PDF reader.

    Args:
        pdf_path: Path to the generated PDF to embed files into
        model: WasReportModel with attachment data

    Returns:
        Path to the modified PDF with embedded files

    Raises:
        FileNotFoundError: If PDF file or attachment files are not found
        ImportError: If pikepdf is not installed
    """
    try:
        # Third-Party Libraries
        import pikepdf
    except ImportError:
        logger.warning("pikepdf not installed - skipping file embedding")
        return pdf_path

    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    # Open the PDF for modification
    try:
        with pikepdf.open(str(pdf_path), allow_overwriting_input=True) as pdf:
            attachment_count = 0

            # Embed required CSV attachments
            for attachment in model.attachments:
                if not attachment.file_path.exists():
                    logger.warning(
                        "Attachment file not found, skipping: %s",
                        attachment.file_path,
                    )
                    continue

                try:
                    # Read file contents
                    with open(attachment.file_path, "rb") as f:
                        file_data = f.read()

                    # Add to PDF attachments
                    pdf.attachments[attachment.filename] = file_data
                    attachment_count += 1
                    logger.debug("Embedded attachment: %s", attachment.filename)

                except Exception as e:
                    logger.error(
                        "Failed to embed attachment %s: %s",
                        attachment.filename,
                        e,
                    )
                    continue

            # Embed conditional Details PDF
            if model.detail_pdf:
                if not model.detail_pdf.file_path.exists():
                    logger.warning(
                        "Details PDF not found, skipping: %s",
                        model.detail_pdf.file_path,
                    )
                else:
                    try:
                        # Read file contents
                        with open(model.detail_pdf.file_path, "rb") as f:
                            file_data = f.read()

                        # Add to PDF attachments
                        pdf.attachments[model.detail_pdf.filename] = file_data
                        attachment_count += 1
                        logger.debug(
                            "Embedded Details PDF: %s",
                            model.detail_pdf.filename,
                        )

                    except Exception as e:
                        logger.error(
                            "Failed to embed Details PDF %s: %s",
                            model.detail_pdf.filename,
                            e,
                        )

            # Save the modified PDF
            pdf.save()

            logger.info(
                "Embedded %d attachments into PDF: %s",
                attachment_count,
                pdf_path,
            )

    except Exception as e:
        logger.error("Failed to embed attachments in PDF: %s", e)
        raise

    return pdf_path


def get_embedded_attachments(pdf_path: Path) -> dict:
    """
    Extract metadata about embedded attachments from a PDF.

    Args:
        pdf_path: Path to PDF file to inspect

    Returns:
        Dictionary mapping filename to True (indicating file is present)

    Raises:
        FileNotFoundError: If PDF file is not found
    """
    try:
        # Third-Party Libraries
        import pikepdf
    except ImportError:
        logger.warning("pikepdf not installed - cannot read attachments")
        return {}

    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    try:
        with pikepdf.open(str(pdf_path)) as pdf:
            # Return list of attachment filenames
            if hasattr(pdf, "attachments"):
                # Just return dict of filenames present
                return {name: True for name in pdf.attachments.keys()}
            return {}

    except Exception as e:
        logger.error("Failed to read attachments from PDF: %s", e)
        raise


def extract_attachment_file(pdf_path: Path, filename: str, output_path: Path) -> Path:
    """
    Extract a specific attachment file from a PDF.

    Args:
        pdf_path: Path to PDF file
        filename: Name of the attachment to extract
        output_path: Path where to save the extracted file

    Returns:
        Path to the extracted file

    Raises:
        FileNotFoundError: If PDF or attachment not found
        ImportError: If pikepdf not installed
    """
    try:
        # Third-Party Libraries
        import pikepdf
    except ImportError:
        raise ImportError("pikepdf is required for attachment extraction")

    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    try:
        with pikepdf.open(str(pdf_path)) as pdf:
            if not hasattr(pdf, "attachments") or filename not in pdf.attachments:
                raise FileNotFoundError(f"Attachment '{filename}' not found in PDF")

            # Extract file data - cast to bytes
            attached_file = pdf.attachments[filename]

            # pikepdf returns AttachedFile which can be cast to bytes
            try:
                file_data = bytes(attached_file)
            except (TypeError, AttributeError):
                # Try alternative access pattern
                if hasattr(attached_file, "read"):
                    file_data = attached_file.read()
                else:
                    raise ValueError(f"Cannot extract data from attachment: {filename}")

            # Write to output path
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, "wb") as f:
                f.write(file_data)

            logger.info("Extracted attachment to: %s", output_path)
            return output_path

    except FileNotFoundError:
        raise
    except Exception as e:
        logger.error("Failed to extract attachment from PDF: %s", e)
        raise
