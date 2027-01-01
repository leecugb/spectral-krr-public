"""Interpret measured spectra with expert statements, mechanism rules, calibration limits and
reference matches. Results remain candidates for review."""
__version__ = '0.5.0'

from .kb import BandKB
from .detect import detect_bands
from .explain import explain_band, rank_candidates
from .analyze import analyze_spectrum
from .semantic_features import characterize_feature
from .similarity import rank_similar
from .insights import (mica_structure_insight, unmodeled_hints,
                       water_hydroxyl_insight)

__all__ = ['BandKB', 'detect_bands', 'explain_band', 'rank_candidates',
           'analyze_spectrum', 'characterize_feature', 'rank_similar',
           'water_hydroxyl_insight', 'mica_structure_insight', 'unmodeled_hints',
           '__version__']
