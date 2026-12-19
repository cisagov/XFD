"""Renderer-neutral data model for WAS report generation."""

# Standard Python Libraries
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class CoverPageData:
    """Data rendered on the report cover page."""

    org_name: str
    report_date: str
    name_width_cm: float


@dataclass(frozen=True)
class ReportCardData:
    """Metric values displayed on the report card page."""

    num_apps: int
    total_info: int
    fixed_to_date: int
    total_vulns: int
    new_vulns: int
    reopened: int
    sensitive: int


@dataclass(frozen=True)
class ChartPaths:
    """Paths to pre-rendered chart PNG images."""

    severity_table: Path
    owasp_graph: Path


@dataclass(frozen=True)
class Attachment:
    """A file embedded in the report's attachments section."""

    title: str
    filename: str
    file_path: Path
    description: str


@dataclass(frozen=True)
class WasReportModel:
    """Complete data contract for rendering a WAS PDF report."""

    cover: CoverPageData
    report_card: ReportCardData
    charts: ChartPaths
    attachments: list[Attachment] = field(default_factory=list)
    detail_pdf: Optional[Attachment] = None
    asset_dir: Path = field(default_factory=lambda: Path("."))


def compute_name_width_cm(org_name: str) -> float:
    """Return the cover page text box width in cm based on org name length."""
    length = len(org_name)
    if length >= 55:
        return 18.0
    if length >= 45:
        return 16.0
    if length >= 40:
        return 13.0
    if length >= 35:
        return 12.0
    if length >= 25:
        return 10.0
    if length >= 14:
        return 8.5
    return 6.0
