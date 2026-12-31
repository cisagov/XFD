"""Unit tests for icon_loader module.

Tests icon asset loading, validation, and ReportLab integration.
"""

# Standard Python Libraries
import pytest
from pathlib import Path

# First-Party Libraries
from was_reports.resources.icon_loader import (
    get_icon_path,
    get_icon_image,
    get_all_icons,
    VALID_ICONS,
    VALID_SIZES,
)


class TestGetIconPath:
    """Test get_icon_path() function."""

    def test_get_icon_path_returns_path_object(self):
        """Test that get_icon_path returns a Path object."""
        result = get_icon_path("globe", size=96)
        assert isinstance(result, Path)

    def test_get_icon_path_valid_icons(self):
        """Test that all valid icons return existing paths."""
        for icon_name in VALID_ICONS:
            path = get_icon_path(icon_name, size=96)
            assert path.exists(), f"Icon file not found: {path}"
            assert path.suffix == ".png", f"Expected PNG, got: {path.suffix}"

    def test_get_icon_path_valid_sizes(self):
        """Test that all valid sizes work."""
        for size in VALID_SIZES:
            path = get_icon_path("globe", size=size)
            assert path.exists()
            assert f"_{size}.png" in str(path)

    def test_get_icon_path_invalid_icon_name(self):
        """Test that invalid icon name raises ValueError."""
        with pytest.raises(ValueError, match="Invalid icon name"):
            get_icon_path("invalid_icon", size=96)

    def test_get_icon_path_invalid_size(self):
        """Test that invalid size raises ValueError."""
        with pytest.raises(ValueError, match="Invalid size"):
            get_icon_path("globe", size=256)

    def test_get_icon_path_negative_size(self):
        """Test that negative size raises ValueError."""
        with pytest.raises(ValueError, match="Invalid size"):
            get_icon_path("globe", size=-96)

    def test_get_icon_path_file_exists(self):
        """Test that returned path points to existing file."""
        path = get_icon_path("assessment", size=48)
        assert path.exists()
        assert path.is_file()

    def test_get_icon_path_naming_convention(self):
        """Test that icon files follow naming convention."""
        path = get_icon_path("security", size=96)
        expected_name = "security_96.png"
        assert path.name == expected_name


class TestGetIconImage:
    """Test get_icon_image() function."""

    def test_get_icon_image_returns_image_object(self):
        """Test that get_icon_image returns a ReportLab Image."""
        result = get_icon_image("globe", size=96)
        # ReportLab Image objects
        assert result is not None
        # Verify it's a Platypus Image (duck typing)
        assert hasattr(result, "__class__")
        assert "Image" in result.__class__.__name__

    def test_get_icon_image_valid_icons(self):
        """Test that all valid icons can be loaded as images."""
        for icon_name in VALID_ICONS:
            img = get_icon_image(icon_name, size=96)
            assert img is not None

    def test_get_icon_image_creation_succeeds(self):
        """Test that icon images can be created without errors."""
        # This is the basic test - if it doesn't raise an exception, it works
        for icon_name in VALID_ICONS:
            for size in VALID_SIZES:
                img = get_icon_image(icon_name, size=size)
                assert img is not None

    def test_get_icon_image_custom_display_width(self):
        """Test that custom display_width parameter works."""
        from reportlab.lib.units import inch

        custom_width = 0.5  # inches
        img = get_icon_image("globe", size=96, display_width=custom_width)
        # Should not raise an error
        assert img is not None

    def test_get_icon_image_invalid_icon_name(self):
        """Test that invalid icon name raises ValueError."""
        with pytest.raises(ValueError):
            get_icon_image("nonexistent", size=96)

    def test_get_icon_image_invalid_size(self):
        """Test that invalid size raises ValueError."""
        with pytest.raises(ValueError):
            get_icon_image("globe", size=512)

    def test_get_icon_image_all_sizes(self):
        """Test that all valid sizes can be loaded."""
        for size in VALID_SIZES:
            img = get_icon_image("assessment", size=size)
            assert img is not None


class TestGetAllIcons:
    """Test get_all_icons() function."""

    def test_get_all_icons_returns_dict(self):
        """Test that get_all_icons returns a dictionary."""
        result = get_all_icons(size=96)
        assert isinstance(result, dict)

    def test_get_all_icons_has_all_icons(self):
        """Test that dict contains all valid icon names."""
        result = get_all_icons(size=96)
        assert set(result.keys()) == VALID_ICONS

    def test_get_all_icons_values_are_paths(self):
        """Test that all values are Path objects."""
        result = get_all_icons(size=96)
        for path in result.values():
            assert isinstance(path, Path)
            assert path.exists()

    def test_get_all_icons_sorted(self):
        """Test that icon names are sorted."""
        result = get_all_icons(size=96)
        icon_names = list(result.keys())
        assert icon_names == sorted(icon_names)

    def test_get_all_icons_valid_sizes(self):
        """Test that all valid sizes work."""
        for size in VALID_SIZES:
            result = get_all_icons(size=size)
            assert len(result) == len(VALID_ICONS)
            for path in result.values():
                assert path.exists()

    def test_get_all_icons_invalid_size(self):
        """Test that invalid size raises ValueError."""
        with pytest.raises(ValueError):
            get_all_icons(size=1024)


class TestIconsExist:
    """Integration tests to verify icon files exist."""

    def test_all_icon_files_exist(self):
        """Test that all expected icon files exist on disk."""
        for icon_name in VALID_ICONS:
            for size in VALID_SIZES:
                path = get_icon_path(icon_name, size=size)
                assert path.exists(), f"Missing icon: {path}"

    def test_icon_files_are_pngs(self):
        """Test that icon files are valid PNG files."""
        for icon_name in VALID_ICONS:
            path = get_icon_path(icon_name, size=96)
            # Check PNG magic number (first 8 bytes)
            with open(path, 'rb') as f:
                magic = f.read(8)
                assert magic[:4] == b'\x89PNG', f"Not a valid PNG: {path}"

    def test_icon_file_sizes_reasonable(self):
        """Test that icon files have reasonable sizes (not 0, not huge)."""
        for icon_name in VALID_ICONS:
            path = get_icon_path(icon_name, size=96)
            size_bytes = path.stat().st_size
            # Icon should be between 100 bytes and 10 KB
            assert 100 < size_bytes < 10000, f"Unexpected file size for {path}: {size_bytes} bytes"
