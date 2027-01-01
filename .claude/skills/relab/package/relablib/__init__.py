"""relablib — reader for the RELAB spectral library (Brown Univ. / NASA PDS).

Conventions shared with usgs_splib and ecospeclib: wavelength ascending in
µm, reflectance on a 0–1 scale, no default band windows.
"""
from .core import DEFAULT_ROOT, RelabLibrary
from .groups import expand, group_of
from .models import AbsorptionFeature, Record, Spectrum

__version__ = '1.2.0'
__all__ = ['RelabLibrary', 'Record', 'Spectrum', 'AbsorptionFeature',
           'DEFAULT_ROOT', 'group_of', 'expand', '__version__']
