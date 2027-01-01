"""Data model for the RELAB spectral library reader.

Mirrors the usgs_splib / ecospeclib conventions so spectra from all three
libraries can be analysed in one frame: wavelength ascending in µm,
reflectance on a 0–1 scale.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# SpectralKRR integration: pin the project-local copy, byte-identical to the
# usgs_splib pipeline, instead of selecting an arbitrary installed package.
from .features import AbsorptionFeature, absorption_feature


@dataclass(frozen=True)
class Record:
    """One RELAB spectrum (one .tab + .xml pair)."""
    spec_id: str            # product id, e.g. 'c01ag0'
    subdir: str             # bdr2 | bdr3 | ftir1 | ftir2
    specimen_id: str        # e.g. 'RB-CMP-036-G0'
    name: str               # specimen_name
    material_type: str      # Rock | Mineral | ...
    mineral_type: str       # e.g. 'Phyllosilicate' ('' if absent)
    mineral_subtype: str    # e.g. 'Antigorite' ('' if absent)
    rock_type: str          # e.g. 'Igneous' ('' if absent)
    instrument: str
    geometry: str           # Bidirectional | Biconical
    range_nm: tuple[float, float]
    records: int            # declared row count in the .tab
    description: str = ''
    collection_location: str = ''
    group: str = ''         # ';'-joined category: RRUFF group(s) or rock class

    @property
    def range_um(self) -> tuple[float, float]:
        return (self.range_nm[0] / 1000.0, self.range_nm[1] / 1000.0)


@dataclass
class Spectrum:
    """Wavelength (µm, ascending, unique) + reflectance (0–1)."""
    wavelength: np.ndarray
    reflectance: np.ndarray
    record: Record | None = None

    def __post_init__(self):
        self.wavelength = np.asarray(self.wavelength, dtype=float)
        self.reflectance = np.asarray(self.reflectance, dtype=float)

    def window(self, lo: float, hi: float) -> tuple[np.ndarray, np.ndarray]:
        """Truncate to [lo, hi] µm (inclusive), returns (x, y) arrays."""
        m = (self.wavelength >= lo) & (self.wavelength <= hi)
        return self.wavelength[m], self.reflectance[m]

    @property
    def sampling(self) -> float:
        """Median sampling interval (µm)."""
        return float(np.median(np.diff(self.wavelength)))

    def absorption_feature(self, lo: float, hi: float,
                           valid: tuple[float, float] = (),
                           continuum: bool = False,
                           smooth: int | None = None) -> AbsorptionFeature:
        """Absorption band analysis; NO default window — always pass
        lo/hi explicitly (same protocol as ecospeclib)."""
        return absorption_feature(self.wavelength, self.reflectance, lo, hi,
                                  valid=valid, continuum=continuum,
                                  smooth=smooth)

    def absorption_center(self, lo: float, hi: float,
                          valid: tuple[float, float] = (),
                          continuum: bool = False) -> float:
        return self.absorption_feature(lo, hi, valid=valid,
                                       continuum=continuum).center

    def absorption_depth(self, lo: float, hi: float,
                         valid: tuple[float, float] = (),
                         continuum: bool = False) -> float:
        return self.absorption_feature(lo, hi, valid=valid,
                                       continuum=continuum).depth
