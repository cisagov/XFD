"""Icon asset loader for WAS report card.

Provides centralized access to report card icons (globe, assessment, security)
from the resources/assets/icons directory. Icons are available at multiple
sizes (48px, 96px) for flexible scaling.

Example:
    Load icon as Path:
    >>> from was_reports.resources.icon_loader import get_icon_path
    >>> globe_path = get_icon_path("globe", size=96)

    Load icon as ReportLab Image flowable:
    >>> from was_reports.resources.icon_loader import get_icon_image
    >>> globe_img = get_icon_image("globe", size=48)
    >>> # Use in reportcard_renderer.py
"""

# Standard Python Libraries
import logging
from pathlib import Path
from typing import Optional

# Third-Party Libraries
from reportlab.lib.units import inch
from reportlab.platypus import Image

logger = logging.getLogger(__name__)

# Valid icon names
VALID_ICONS = {"globe", "assessment", "security"}
VALID_SIZES = {48, 96}

# Icon descriptions for reference
ICON_DESCRIPTIONS = {
    "globe": "Total Webapps",
    "assessment": "Information Gathered",
    "security": "Vulnerabilities Fixed to Date",
}


def _get_icons_directory() -> Path:
    """Get the icons directory path.

    Returns:
        Path to icons directory
    """
    return Path(__file__).parent / "assets" / "icons"


def get_icon_path(icon_name: str, size: int = 96) -> Path:
    """Get the file path to an icon PNG.

    Args:
        icon_name: Icon name ("globe", "assessment", "security")
        size: Icon size in pixels (48 or 96, default 96)

    Returns:
        Path to PNG file

    Raises:
        ValueError: If icon_name or size is invalid
        FileNotFoundError: If icon file doesn't exist

    Example:
        >>> path = get_icon_path("globe", size=96)
        >>> print(path)
        /path/to/resources/assets/icons/globe_96.png
    """
    if icon_name not in VALID_ICONS:
        raise ValueError(
            f"Invalid icon name '{icon_name}'. "
            f"Must be one of: {', '.join(sorted(VALID_ICONS))}"
        )

    if size not in VALID_SIZES:
        raise ValueError(
            f"Invalid size {size}. "
            f"Must be one of: {', '.join(map(str, sorted(VALID_SIZES)))}"
        )

    icon_path = _get_icons_directory() / f"{icon_name}_{size}.png"

    if not icon_path.exists():
        raise FileNotFoundError(
            f"Icon file not found: {icon_path}\n"
            f"Available icons: {', '.join(sorted(VALID_ICONS))}"
        )

    return icon_path


def get_icon_image(
    icon_name: str,
    size: int = 96,
    display_width: Optional[float] = None,
) -> Image:
    """Get a ReportLab Image flowable for an icon.

    Converts pixel size to ReportLab inches (72 DPI) and returns an Image
    flowable ready for use in PDF generation.

    Args:
        icon_name: Icon name ("globe", "assessment", "security")
        size: Icon size in pixels (48 or 96, default 96)
        display_width: Optional override for display width (in inches).
                       If None, calculated from size at 72 DPI.

    Returns:
        ReportLab Image flowable with width/height set

    Raises:
        ValueError: If icon_name or size is invalid
        FileNotFoundError: If icon file doesn't exist

    Example:
        >>> from reportlab.lib.units import inch
        >>> icon_img = get_icon_image("globe", size=48)
        >>> # Icon will be 48/72 inches (0.67 inches) wide
    """
    icon_path = get_icon_path(icon_name, size)

    # Convert pixels to inches at 72 DPI (ReportLab standard)
    width_inches = size / 72.0 if display_width is None else display_width

    try:
        img = Image(str(icon_path), width=width_inches * inch, height=width_inches * inch)
        logger.debug(f"Loaded icon: {icon_name}_{size}.png ({width_inches:.2f}in)")
        return img
    except Exception as e:
        logger.error(f"Failed to load icon {icon_name}: {e}")
        raise


def get_all_icons(size: int = 96) -> dict[str, Path]:
    """Get paths to all available icons at specified size.

    Args:
        size: Icon size in pixels (48 or 96, default 96)

    Returns:
        Dictionary mapping icon names to Path objects

    Raises:
        ValueError: If size is invalid
        FileNotFoundError: If any icon file doesn't exist

    Example:
        >>> all_icons = get_all_icons(size=96)
        >>> for name, path in all_icons.items():
        ...     print(f"{name}: {path}")
        globe: /path/to/globe_96.png
        assessment: /path/to/assessment_96.png
        security: /path/to/security_96.png
    """
    return {
        icon_name: get_icon_path(icon_name, size)
        for icon_name in sorted(VALID_ICONS)
    }
