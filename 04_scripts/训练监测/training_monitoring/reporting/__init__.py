# -*- coding: utf-8 -*-
"""
training_monitoring.reporting package

Important: configure Matplotlib font for Chinese BEFORE importing writer/sections,
otherwise plots may be created with default DejaVu Sans (no CJK glyphs).
"""

from __future__ import annotations

from pathlib import Path

def _setup_matplotlib_cn_font() -> None:
    """
    Force Matplotlib to use a CJK-capable font by registering a font file.
    This avoids relying on font 'family name' lookup (often fails in venv/macOS).
    """
    try:
        import matplotlib
        from matplotlib import font_manager

        # macOS built-in CJK fonts (prefer PingFang)
        candidate_paths = [
            Path("/System/Library/Fonts/PingFang.ttc"),
            Path("/System/Library/Fonts/STHeiti Medium.ttc"),
            Path("/System/Library/Fonts/STHeiti Light.ttc"),
            Path("/System/Library/Fonts/Songti.ttc"),
            Path("/Library/Fonts/Arial Unicode.ttf"),  # if present
        ]

        for p in candidate_paths:
            if p.exists():
                font_manager.fontManager.addfont(str(p))
                prop = font_manager.FontProperties(fname=str(p))
                font_name = prop.get_name()

                # Make it the default
                matplotlib.rcParams["font.family"] = font_name
                matplotlib.rcParams["font.sans-serif"] = [font_name]
                matplotlib.rcParams["axes.unicode_minus"] = False

                print(f"[REPORT] Matplotlib CJK font set: {font_name} ({p})")
                return

        print("[REPORT] WARNING: No CJK font file found; Chinese may render as squares.")

    except Exception as e:
        print(f"[REPORT] WARNING: Failed to set Matplotlib font: {e}")


# ✅ Must run before importing writer/sections
_setup_matplotlib_cn_font()

# export API
from .writer import write_outputs  # noqa: E402,F401