"""Data models for the ECOSTRESS/ASTER spectral library reader."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

# SpectralKRR integration: always use the project-local copy.  Its bytes are
# identical to the usgs_splib feature pipeline, while avoiding environment-
# dependent imports and that package's unrelated metadata dependencies.
from . import features as _features


@dataclass(frozen=True)
class Record:
    """One spectrum file in the library index (paths only, no data loaded)."""

    category: str     # mineral / soil / vegetation / rock / ...
    name: str         # header 'Name', e.g. 'Olivine (Fo11) (Fe+2,Mg)2SiO4'
    sample_no: str    # header 'Sample No.', e.g. 'olivine_10'
    mclass: str       # Class,    e.g. 'Silicate'
    subclass: str     # Subclass, e.g. 'Nesosilicate'
    grain: str        # Particle Size: coarse / fine / medium / solid
    wrange: str       # Wavelength Range: tir / vswir / all
    owner: str        # JHU / JPL / ASU / USGS
    instrument: str   # nicolet / beckman / ...
    measurement: str  # 'Bidirectional reflectance' / ...
    location: Path
    ancillary: Path | None = None

    @property
    def sample_id(self) -> str:
        """Grouping key across grain sizes and instruments."""
        return self.sample_no.strip().lower().replace('.', '_')

    @property
    def fo(self) -> int | None:
        """Forsterite number parsed from Name, e.g. 'Olivine (Fo91)'."""
        m = re.search(r'Fo\s*(\d+)', self.name)
        return int(m.group(1)) if m else None

    @property
    def is_reflectance(self) -> bool:
        return 'reflectance' in self.measurement.lower()


@dataclass
class Spectrum:
    """A loaded spectrum: ascending wavelength axis (µm) + reflectance (0–1).

    Feature extraction uses the usgs_splib pipeline when installed,
    else the vendored copy in ecospeclib.features (identical code).
    """

    record: Record
    wavelength: np.ndarray
    reflectance: np.ndarray

    def window(self, lo: float, hi: float) -> tuple[np.ndarray, np.ndarray]:
        """Valid (reflectance > 0) samples inside [lo, hi] microns."""
        mask = (self.reflectance > 0) & (self.wavelength >= lo) & (self.wavelength <= hi)
        return self.wavelength[mask], self.reflectance[mask]

    def sampling(self, lo: float, hi: float) -> float:
        """Median sampling interval (microns) inside [lo, hi]."""
        x, _ = self.window(lo, hi)
        return float(np.median(np.diff(x))) if x.size > 1 else float('nan')

    def normalized(self, lo: float, hi: float) -> tuple[np.ndarray, np.ndarray]:
        """Min-max normalised window, as used for offset stacking."""
        x, y = self.window(lo, hi)
        span = y.max() - y.min()
        return x, (y - y.min()) / span if span else y * 0.0

    def absorption_center(self, lo: float, hi: float,
                          valid: tuple[float, float],
                          continuum: bool = False) -> float:
        """Sub-pixel absorption minimum (microns); scalar shortcut."""
        return _features.absorption_center(self.wavelength, self.reflectance, lo, hi, valid,
                                 continuum=continuum)

    def absorption_feature(self, lo: float, hi: float,
                           valid: tuple[float, float],
                           continuum: bool = False):
        """Full AbsorptionFeature: center / discrete / correction / reliable."""
        return _features.absorption_feature(self.wavelength, self.reflectance, lo, hi, valid,
                                  continuum=continuum)

    def absorption_depth(self, lo: float, hi: float,
                         hull_lo: float, hull_hi: float,
                         smooth: int | None = None) -> tuple[float, float]:
        """(center, depth) on the continuum-removed spectrum."""
        return _features.absorption_depth(self.wavelength, self.reflectance, lo, hi,
                                hull_lo=hull_lo, hull_hi=hull_hi, smooth=smooth)
