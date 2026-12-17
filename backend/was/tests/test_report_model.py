"""Tests for the WAS report data model."""

# Standard Python Libraries
import dataclasses
from pathlib import Path

# Third-Party Libraries
import pytest
from was_reports.reporting.report_model import (
    Attachment,
    ChartPaths,
    CoverPageData,
    ReportCardData,
    WasReportModel,
    compute_name_width_cm,
)


class TestCoverPageData:
    def test_construction(self):
        cover = CoverPageData(
            org_name="Test Organization",
            report_date="01 Jan 2026",
            name_width_cm=8.5,
        )
        assert cover.org_name == "Test Organization"
        assert cover.report_date == "01 Jan 2026"
        assert cover.name_width_cm == 8.5

    def test_frozen(self):
        cover = CoverPageData(
            org_name="Test", report_date="01 Jan 2026", name_width_cm=6.0
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            cover.org_name = "Changed"


class TestReportCardData:
    def test_construction(self):
        rc = ReportCardData(
            num_apps=5,
            total_info=12,
            fixed_to_date=30,
            total_vulns=7,
            new_vulns=3,
            reopened=1,
            sensitive=2,
        )
        assert rc.num_apps == 5
        assert rc.total_info == 12
        assert rc.fixed_to_date == 30
        assert rc.total_vulns == 7
        assert rc.new_vulns == 3
        assert rc.reopened == 1
        assert rc.sensitive == 2

    def test_frozen(self):
        rc = ReportCardData(
            num_apps=5,
            total_info=12,
            fixed_to_date=30,
            total_vulns=7,
            new_vulns=3,
            reopened=1,
            sensitive=2,
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            rc.total_vulns = 99

    def test_zero_values(self):
        rc = ReportCardData(
            num_apps=0,
            total_info=0,
            fixed_to_date=0,
            total_vulns=0,
            new_vulns=0,
            reopened=0,
            sensitive=0,
        )
        assert rc.total_vulns == 0
        assert rc.new_vulns == 0


class TestChartPaths:
    def test_construction(self):
        charts = ChartPaths(
            severity_table=Path("/tmp/severity_table.png"),
            owasp_graph=Path("/tmp/owasp_graph.png"),
        )
        assert charts.severity_table == Path("/tmp/severity_table.png")
        assert charts.owasp_graph == Path("/tmp/owasp_graph.png")

    def test_frozen(self):
        charts = ChartPaths(
            severity_table=Path("/tmp/a.png"),
            owasp_graph=Path("/tmp/b.png"),
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            charts.severity_table = Path("/tmp/other.png")


class TestAttachment:
    def test_construction(self):
        att = Attachment(
            title="Findings List",
            filename="vulnerability-list-TAG.csv",
            file_path=Path("/tmp/vulnerability-list-TAG.csv"),
            description="Detailed breakdown of all vulnerabilities.",
        )
        assert att.title == "Findings List"
        assert att.filename == "vulnerability-list-TAG.csv"
        assert att.file_path == Path("/tmp/vulnerability-list-TAG.csv")
        assert att.description == "Detailed breakdown of all vulnerabilities."


class TestWasReportModel:
    @pytest.fixture()
    def sample_model(self):
        return WasReportModel(
            cover=CoverPageData(
                org_name="Org", report_date="01 Jan 2026", name_width_cm=6.0
            ),
            report_card=ReportCardData(
                num_apps=3,
                total_info=5,
                fixed_to_date=10,
                total_vulns=2,
                new_vulns=1,
                reopened=0,
                sensitive=0,
            ),
            charts=ChartPaths(
                severity_table=Path("/tmp/sev.png"),
                owasp_graph=Path("/tmp/owasp.png"),
            ),
        )

    def test_construction(self, sample_model):
        assert sample_model.cover.org_name == "Org"
        assert sample_model.report_card.num_apps == 3

    def test_default_attachments_empty(self, sample_model):
        assert sample_model.attachments == []

    def test_default_detail_pdf_none(self, sample_model):
        assert sample_model.detail_pdf is None

    def test_default_asset_dir(self, sample_model):
        assert sample_model.asset_dir == Path(".")

    def test_with_attachments(self):
        att = Attachment(
            title="FAQ",
            filename="FAQ.pdf",
            file_path=Path("/tmp/FAQ.pdf"),
            description="FAQ document.",
        )
        model = WasReportModel(
            cover=CoverPageData(
                org_name="Org", report_date="01 Jan 2026", name_width_cm=6.0
            ),
            report_card=ReportCardData(
                num_apps=1,
                total_info=0,
                fixed_to_date=0,
                total_vulns=0,
                new_vulns=0,
                reopened=0,
                sensitive=0,
            ),
            charts=ChartPaths(
                severity_table=Path("/tmp/sev.png"),
                owasp_graph=Path("/tmp/owasp.png"),
            ),
            attachments=[att],
        )
        assert len(model.attachments) == 1
        assert model.attachments[0].title == "FAQ"

    def test_with_detail_pdf(self):
        detail = Attachment(
            title="Details PDF",
            filename="details.pdf",
            file_path=Path("/tmp/details.pdf"),
            description="Detail report.",
        )
        model = WasReportModel(
            cover=CoverPageData(
                org_name="Org", report_date="01 Jan 2026", name_width_cm=6.0
            ),
            report_card=ReportCardData(
                num_apps=1,
                total_info=0,
                fixed_to_date=0,
                total_vulns=0,
                new_vulns=0,
                reopened=0,
                sensitive=0,
            ),
            charts=ChartPaths(
                severity_table=Path("/tmp/sev.png"),
                owasp_graph=Path("/tmp/owasp.png"),
            ),
            detail_pdf=detail,
        )
        assert model.detail_pdf is not None
        assert model.detail_pdf.filename == "details.pdf"


class TestComputeNameWidthCm:
    @pytest.mark.parametrize(
        "length, expected",
        [
            (0, 6.0),
            (1, 6.0),
            (13, 6.0),
            (14, 8.5),
            (24, 8.5),
            (25, 10.0),
            (34, 10.0),
            (35, 12.0),
            (39, 12.0),
            (40, 13.0),
            (44, 13.0),
            (45, 16.0),
            (54, 16.0),
            (55, 18.0),
            (100, 18.0),
        ],
    )
    def test_thresholds(self, length, expected):
        name = "A" * length
        assert compute_name_width_cm(name) == expected

    def test_empty_string(self):
        assert compute_name_width_cm("") == 6.0

    def test_exact_boundary_values(self):
        assert compute_name_width_cm("A" * 14) == 8.5
        assert compute_name_width_cm("A" * 25) == 10.0
        assert compute_name_width_cm("A" * 35) == 12.0
        assert compute_name_width_cm("A" * 40) == 13.0
        assert compute_name_width_cm("A" * 45) == 16.0
        assert compute_name_width_cm("A" * 55) == 18.0
