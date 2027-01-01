"""Data models for the USGS splib07 reader."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class Record:
    """One spectrum file in the library index (paths only, no data loaded)."""

    category: str   # Minerals / Coatings / Vegetation / ...
    name: str       # e.g. 'Muscovite_GDS113_Ruby'
    sensor: str     # BECK / ASDFR / ASDHR / ASDNG / NIC4 / AVIRIS
    quality: str    # e.g. 'a', 'aaa'
    mtype: str      # AREF / RREF / RTGC / TRAN
    location: Path
    errorbar: Path | None = None
    group: str = ''  # mineral group from HTMLmetadata (Minerals chapter only)

    @property
    def sensor_key(self) -> str:
        """Wavelength-table key: all ASD variants share one wavelength file."""
        return 'ASD' if 'ASD' in self.sensor else self.sensor

    @property
    def meta_filename(self) -> str:
        """HTMLmetadata file name for this spectrum."""
        return f'{self.name}_{self.sensor}{self.quality}_{self.mtype}.html'

    @property
    def sample_id(self) -> str:
        """Second '_' token, e.g. 'GDS113' / 'GDS113a' / 'HS146.1B'."""
        parts = self.name.split('_')
        return parts[1] if len(parts) > 1 else self.name


@dataclass
class Spectrum:
    """A loaded spectrum: shared wavelength axis + reflectance."""

    record: Record
    wavelength: np.ndarray
    reflectance: np.ndarray

    def window(self, lo: float, hi: float) -> tuple[np.ndarray, np.ndarray]:
        """Valid (reflectance > 0) samples inside [lo, hi] microns."""
        mask = (self.reflectance > 0) & (self.wavelength >= lo) & (self.wavelength <= hi)
        return self.wavelength[mask], self.reflectance[mask]

    def sampling(self, lo: float, hi: float) -> float:
        """Median sampling interval (microns) inside [lo, hi] — precision indicator."""
        x, _ = self.window(lo, hi)
        return float(np.median(np.diff(x))) if x.size > 1 else float('nan')

    def normalized(self, lo: float, hi: float) -> tuple[np.ndarray, np.ndarray]:
        """Min-max normalised window, as used for offset stacking."""
        x, y = self.window(lo, hi)
        span = y.max() - y.min()
        return x, (y - y.min()) / span if span else y * 0.0

    def absorption_center(self, lo: float = 2.18, hi: float = 2.50,
                          valid: tuple[float, float] = (2.15, 2.35),
                          continuum: bool = False) -> float:
        """Sub-pixel absorption minimum (microns); scalar shortcut."""
        from .features import absorption_center
        return absorption_center(self.wavelength, self.reflectance, lo, hi, valid,
                                 continuum=continuum)

    def absorption_feature(self, lo: float = 2.18, hi: float = 2.50,
                           valid: tuple[float, float] = (2.15, 2.35),
                           continuum: bool = False):
        """Full AbsorptionFeature: center / discrete / correction / sampling."""
        from .features import absorption_feature
        return absorption_feature(self.wavelength, self.reflectance, lo, hi, valid,
                                  continuum=continuum)

    def absorption_depth(self, lo: float = 2.18, hi: float = 2.35,
                         hull_lo: float = 2.0, hull_hi: float = 2.5,
                         smooth: int | None = None) -> tuple[float, float]:
        """(center, depth) on the continuum-removed spectrum (dep2200 style)."""
        from .features import absorption_depth
        return absorption_depth(self.wavelength, self.reflectance, lo, hi,
                                hull_lo=hull_lo, hull_hi=hull_hi, smooth=smooth)
