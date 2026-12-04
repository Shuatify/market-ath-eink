"""Shared grayscale and geometry tokens (native screen pixels)."""
BACKGROUND = 255
INK = 17
MUTED_INK = 70
CHANGE_INK = 60
RULE = 190
DIVIDER = 215
GRID = 210
TRACK = 220
TRACK_FILL = 30
CHART_SHADE = 231
SERIES_INK = (20, 100)
SECONDARY_LEGEND = 90

HEADER_HEIGHT = 79
ATH_COLUMN_GAP = 42
ATH_ROW_GAP = 20
CHART_TOP = 154
COMPACT_CHART_TOP = 118
CHART_BOTTOM = 62
CHART_LEFT = 106
CHART_RIGHT = 10
MIN_PLOT_HEIGHT = 120
MIN_PLOT_WIDTH = 160


def status_suffix(series):
    if 'CACHED' in series.warning:
        return ' [C]'
    return ' [S]' if series.warning and series.points else ''
