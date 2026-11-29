"""Share the production native HUD geometry with clip extraction tools."""
from importlib import import_module

geometry = import_module("src.map_handlers.Cradle of Death.geometry")
SIZES = geometry.SIZES
panel_box = geometry.panel_box
