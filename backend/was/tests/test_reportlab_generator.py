"""Tests for ReportLab font registration and page templates."""

# Standard Python Libraries
from pathlib import Path
import tempfile

# Third-Party Libraries
import pytest
from reportlab.lib.colors import CMYKColor, Color
from reportlab.pdfbase import pdfmetrics
from was_reports.reporting import reportlab_generator as gen
from was_reports.resources import report_resource_root


class TestColorConstants:
    """Test that color constants are properly converted to ReportLab colors."""

    def test_dhs_blue_is_cmyk_color(self):
        """DHS_BLUE should be a CMYKColor instance."""
        assert isinstance(gen.DHS_BLUE, CMYKColor)

    def test_dhs_light_blue_is_cmyk_color(self):
        """DHS_LIGHT_BLUE should be a CMYKColor instance."""
        assert isinstance(gen.DHS_LIGHT_BLUE, CMYKColor)

    def test_dhs_white_is_cmyk_color(self):
        """DHS_WHITE should be a CMYKColor instance."""
        assert isinstance(gen.DHS_WHITE, CMYKColor)

    def test_table_header_bg_is_hex_color(self):
        """TABLE_HEADER_BG should be a Color instance (from HexColor)."""
        assert isinstance(gen.TABLE_HEADER_BG, Color)

    def test_table_text_is_hex_color(self):
        """TABLE_TEXT should be a Color instance (from HexColor)."""
        assert isinstance(gen.TABLE_TEXT, Color)

    def test_metric_green_is_hex_color(self):
        """METRIC_GREEN should be a Color instance (from HexColor)."""
        assert isinstance(gen.METRIC_GREEN, Color)

    def test_metric_red_is_hex_color(self):
        """METRIC_RED should be a Color instance (from HexColor)."""
        assert isinstance(gen.METRIC_RED, Color)

    def test_metric_amber_is_hex_color(self):
        """METRIC_AMBER should be a Color instance (from HexColor)."""
        assert isinstance(gen.METRIC_AMBER, Color)


class TestRegisterFonts:
    """Test font registration with Franklin Gothic variants."""

    def test_register_fonts_success(self):
        """register_fonts should register all 4 Franklin Gothic variants."""
        asset_dir = report_resource_root()

        # Register fonts
        gen.register_fonts(asset_dir)

        # Verify all 4 variants are registered
        font_names = [
            "FranklinGothic",
            "FranklinGothic-Bold",
            "FranklinGothic-Italic",
            "FranklinGothic-BoldItalic",
        ]
        for font_name in font_names:
            font = pdfmetrics.getFont(font_name)
            assert font is not None, f"Font {font_name} should be registered"

    def test_register_fonts_family(self):
        """register_fonts should register the font family."""
        asset_dir = report_resource_root()

        # Register fonts
        gen.register_fonts(asset_dir)

        # Verify the family is registered
        family = pdfmetrics.getFont("FranklinGothic")
        assert family is not None

    def test_register_fonts_missing_directory_raises(self):
        """register_fonts should raise if the assets/fonts directory does not exist."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create a fake asset directory with no assets/fonts subdirectory
            fake_asset_dir = Path(tmpdir)

            # This should raise because assets/fonts directory doesn't exist
            with pytest.raises(
                Exception
            ):  # FileNotFoundError or ValueError from ReportLab
                gen.register_fonts(fake_asset_dir)

    def test_register_fonts_missing_font_file_raises(self):
        """register_fonts should raise if a font file is missing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create a fake asset directory with an empty assets/fonts subdirectory
            fake_asset_dir = Path(tmpdir)
            assets_dir = fake_asset_dir / "assets"
            fonts_dir = assets_dir / "fonts"
            fonts_dir.mkdir(parents=True)

            # This should raise because font files are missing
            with pytest.raises(
                Exception
            ):  # FileNotFoundError or ValueError from ReportLab
                gen.register_fonts(fake_asset_dir)


class TestWasDocTemplate:
    """Test WasDocTemplate initialization and structure."""

    def test_construction_without_error(self):
        """WasDocTemplate should construct without error."""
        asset_dir = report_resource_root()

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp_path = tmp.name

        try:
            # Register fonts first (required for initialization)
            gen.register_fonts(asset_dir)

            # Construct the template (asset_directory is a required positional arg)
            doc = gen.WasDocTemplate(tmp_path, asset_dir)
            assert doc is not None
        finally:
            # Clean up
            Path(tmp_path).unlink(missing_ok=True)

    def test_has_exactly_three_page_templates(self):
        """WasDocTemplate should have exactly 3 page templates."""
        asset_dir = report_resource_root()

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp_path = tmp.name

        try:
            gen.register_fonts(asset_dir)
            doc = gen.WasDocTemplate(tmp_path, asset_dir)

            assert len(doc.pageTemplates) == 3
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_page_templates_in_correct_order(self):
        """Page templates should be CoverPage, TOCPage, ContentPage in order."""
        asset_dir = report_resource_root()

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp_path = tmp.name

        try:
            gen.register_fonts(asset_dir)
            doc = gen.WasDocTemplate(tmp_path, asset_dir)

            template_ids = [pt.id for pt in doc.pageTemplates]
            # Note: Templates ordered as [TOCPage, ContentPage, CoverPage] to fix TOC layout
            # The first template in addPageTemplates() is used for initial rendering
            expected_ids = ["TOCPage", "ContentPage", "CoverPage"]
            assert template_ids == expected_ids
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_page_templates_have_correct_frame_ids(self):
        """Each page template's frame should have the correct id."""
        asset_dir = report_resource_root()

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp_path = tmp.name

        try:
            gen.register_fonts(asset_dir)
            doc = gen.WasDocTemplate(tmp_path, asset_dir)

            # Templates are ordered as [TOCPage, ContentPage, CoverPage]
            # This ordering is critical: the first template determines initial content frame
            # TOCPage should have id "toc"
            toc_template = doc.pageTemplates[0]
            assert toc_template.frames[0].id == "toc"

            # ContentPage frame should have id "content"
            content_template = doc.pageTemplates[1]
            assert content_template.frames[0].id == "content"

            # CoverPage frame should have id "cover"
            cover_template = doc.pageTemplates[2]
            assert cover_template.frames[0].id == "cover"
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_pagesize_is_letter(self):
        """Check WasDocTemplate pagesize is letter."""
        # Third-Party Libraries
        from reportlab.lib.pagesizes import letter

        asset_dir = report_resource_root()

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp_path = tmp.name

        try:
            gen.register_fonts(asset_dir)
            doc = gen.WasDocTemplate(tmp_path, asset_dir)

            assert doc.pagesize == letter
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_asset_directory_stored(self):
        """Check WasDocTemplate stores the asset_directory."""
        asset_dir = report_resource_root()

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp_path = tmp.name

        try:
            gen.register_fonts(asset_dir)
            doc = gen.WasDocTemplate(tmp_path, asset_dir)

            assert doc.asset_directory == asset_dir
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_frame_dimensions_positive(self):
        """All frame dimensions should be positive."""
        asset_dir = report_resource_root()

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp_path = tmp.name

        try:
            gen.register_fonts(asset_dir)
            doc = gen.WasDocTemplate(tmp_path, asset_dir)

            for template in doc.pageTemplates:
                for frame in template.frames:
                    assert frame.width > 0, f"Frame {frame.id} width should be positive"
                    assert (
                        frame.height > 0
                    ), f"Frame {frame.id} height should be positive"
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_frame_dimensions_within_page_bounds(self):
        """Frame dimensions should be within page bounds."""
        # Third-Party Libraries
        from reportlab.lib.pagesizes import letter

        asset_dir = report_resource_root()

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp_path = tmp.name

        try:
            gen.register_fonts(asset_dir)
            doc = gen.WasDocTemplate(tmp_path, asset_dir)

            page_width, page_height = letter

            for template in doc.pageTemplates:
                for frame in template.frames:
                    # Frame should fit within page
                    assert (
                        frame.x1 >= 0
                    ), f"Frame {frame.id} x1={frame.x1} should be >= 0"
                    assert (
                        frame.y1 >= 0
                    ), f"Frame {frame.id} y1={frame.y1} should be >= 0"
                    # Right edge of frame should not exceed page width
                    x2 = frame.x1 + frame.width
                    assert (
                        x2 <= page_width
                    ), f"Frame {frame.id} right edge {x2} exceeds page width {page_width}"
                    # Top edge of frame should not exceed page height
                    y2 = frame.y1 + frame.height
                    assert (
                        y2 <= page_height
                    ), f"Frame {frame.id} top edge {y2} exceeds page height {page_height}"
        finally:
            Path(tmp_path).unlink(missing_ok=True)
