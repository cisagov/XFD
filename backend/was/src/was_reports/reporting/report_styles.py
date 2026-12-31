"""Visual constants for WAS report rendering.

All values extracted from the reference template (NEW_BIG.mustache) and ReportLab generators.
"""

# --- Document Colors (from NEW_BIG.mustache) ---
# CMYK tuples: (cyan, magenta, yellow, key/black)

DHS_BLUE = (1.0, 0.45, 0.0, 0.37)
DHS_LIGHT_BLUE = (1.0, 0.16, 0.0, 0.27)
DHS_GRAY = (0.0, 0.0, 0.0, 0.28)
DHS_DARK_GRAY = "#808080"
DHS_BLUE_GRAY = (0.77, 0.51, 0.34, 0.25)
DHS_WHITE = (0.0, 0.0, 0.0, 0.0)

TABLE_HEADER_BG = "#123360"
TABLE_ROW_ALT = "#E2EAED"
TABLE_TEXT = "#113260"

# --- Metric Colors (from WAS_report_creator.py) ---

METRIC_GREEN = "#5e9732"
METRIC_RED = "#c41230"
METRIC_AMBER = "#FFC702"

# --- Chart Severity Colors (from WAS_report_creator.py) ---
# RGB tuples: (red, green, blue) 0-255

SEVERITY_MINIMAL = (255, 255, 153)
SEVERITY_MEDIUM = (255, 204, 102)
SEVERITY_SERIOUS = (255, 153, 153)
SEVERITY_CRITICAL = (255, 102, 102)
SEVERITY_URGENT = (204, 0, 0)
PLOT_GRAY = (245, 245, 245)

SEVERITY_COLORS = {
    1: SEVERITY_MINIMAL,
    2: SEVERITY_MEDIUM,
    3: SEVERITY_SERIOUS,
    4: SEVERITY_CRITICAL,
    5: SEVERITY_URGENT,
}

# --- Other Colors ---

METHODOLOGY_ALT_ROW = "#d6e3ec"
LINK_COLOR_URL = "blue"
LINK_COLOR_INTERNAL = "black"

# --- Font Configuration (from NEW_BIG.mustache) ---

FONT_FAMILY = "Franklin Gothic"
FONT_DIR = "assets/fonts"
FONT_FILES = {
    "regular": "Franklin Gothic.ttf",
    "bold": "Franklin Gothic-Bold.ttf",
    "italic": "Franklin Gothic-Italic.ttf",
    "bold_italic": "Franklin Gothic-BoldItalic.ttf",
}

FONT_SIZE_BASE = 11
FONT_SIZE_BOLD = 10
FONT_SIZE_RCSUB = 18
FONT_SIZE_RCBIGNUM = 22
FONT_SIZE_LARGE = 12
FONT_SIZE_HUGE = 25
PARSKIP_PT = 12

# Chart-specific font sizes (from WAS_report_creator.py)
CHART_FONT_SIZE_HEADER = 16
CHART_FONT_SIZE_CELL = 14
CHART_CELL_HEIGHT = 30

# --- Page Dimensions (from NEW_BIG.mustache) ---

PAGE_WIDTH_IN = 8.5
PAGE_HEIGHT_IN = 11.0

MARGIN_TOP_IN = 0.55
MARGIN_BOTTOM_IN = 0.75
MARGIN_LEFT_IN = 0.75
MARGIN_RIGHT_IN = 0.75

COVER_MARGIN_TOP_CM = 18.0
COVER_MARGIN_BOTTOM_IN = 0.8
COVER_MARGIN_LEFT_IN = 0.75
COVER_MARGIN_RIGHT_IN = 0.8

TOC_MARGIN_TOP_IN = 2.6  # Increased for proper spacing between logo and TOC title
TOC_MARGIN_BOTTOM_IN = 0.8
TOC_MARGIN_LEFT_IN = 0.8
TOC_MARGIN_RIGHT_IN = 0.8

# --- Chart Dimensions (from WAS_report_creator.py) ---

SEVERITY_TABLE_WIDTH_PX = 648
SEVERITY_TABLE_HEIGHT_PX = 144
OWASP_GRAPH_WIDTH_PX = 648
OWASP_GRAPH_HEIGHT_PX = 280

# Report card placement — LaTeX put(x, y) coordinates from template
# These are reference values; the renderer must translate to ReportLab coordinates.
RC_CHART_SEVERITY_X = 37
RC_CHART_SEVERITY_Y = 340
RC_CHART_OWASP_X = 37
RC_CHART_OWASP_Y = 110
RC_CHART_DISPLAY_WIDTH_IN = 6.75
