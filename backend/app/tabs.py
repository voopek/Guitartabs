"""Backward-compatible imports for older code.

The project was split into focused modules in v0.2.0. New code should import
from guitar.py, positioning.py, models.py, and renderer.py directly.
"""

from .guitar import TUNINGS, possible_positions
from .models import NoteEvent, PositionStyle as TabStyle, TabNote
from .positioning import choose_low_riff_positions, choose_positions, position_cost
from .renderer import render_ascii_tab
