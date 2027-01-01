"""USGS Spectral Library v7 — modern reader.

Index once, search cheaply, load spectra lazily with caching. No mutation of
the library directory; metadata parses are cached to a JSON sidecar.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from .metadata import MetadataStore
from .models import Record, Spectrum

log = logging.getLogger(__name__)

_SENSORS = r'(BECK|ASDFR|ASDHR|ASDNG|NIC4|AVIRIS)'
_SPECTRUM_RE = re.compile(
    r'splib07a_(.*?)_' + _SENSORS + r'([abcduA]{1,3})_(AREF|RREF|RTGC|TRAN)\.txt$')
_ERRORBAR_RE = re.compile(
    r'errorbars_for_splib07(?:a|b)_(.*?)_' + _SENSORS + r'[abcduA]{1,3}'
    r'_(?:AREF|RREF|RTGC|TRAN)\.txt$')
_AUX_RE = re.compile(r'splib07(?:a|b)_(Bandpass_\(FWHM\)|Wavelengths)_(.*?)_.*')

CHAPTER_CATEGORIES = {
    'ChapterM_Minerals': 'Minerals',
    'ChapterA_ArtificialMaterials': 'ArtificialMaterials',
    'ChapterC_Coatings': 'Coatings',
    'ChapterL_Liquids': 'Liquids',
    'ChapterO_OrganicCompounds': 'OrganicCompounds',
    'ChapterS_SoilsAndMixtures': 'SoilsAndMixtures',
    'ChapterV_Vegetation': 'Vegetation',
}


class USGSLibrary:
    """Index + lazy loader for a USGS splib07 ASCII distribution.

    `path` resolution order: explicit argument → $USGS_SPLIB → built-in
    default. Set the environment variable for portable use:

        setx USGS_SPLIB "D:/usgs_splib07"      (Windows)
        export USGS_SPLIB=/data/usgs_splib07   (POSIX)
    """

    DEFAULT_PATH = 'D:/usgs_splib07'
    ENV_VAR = 'USGS_SPLIB'

    def __init__(self, path=None, subdir: str = 'ASCIIdata_splib07a',
                 cache_metadata: bool = True):
        self.path = Path(path or os.environ.get(self.ENV_VAR)
                         or self.DEFAULT_PATH)
        self.data_dir = self.path / 'ASCIIdata' / subdir
        if not self.data_dir.is_dir():
            raise FileNotFoundError(
                f'splib07 ASCII data directory not found: {self.data_dir}\n'
                f'pass `path=`, or set the {self.ENV_VAR} environment variable '
                f'(got {self.path})')
        self.records: list[Record] = []
        self.sensor_wavelengths: dict[str, Path] = {}
        self.sensor_bandpass: dict[str, Path] = {}
        self.metadata = MetadataStore(self.path / 'HTMLmetadata',
                                      use_cache=cache_metadata)
        self._wl_cache: dict[str, np.ndarray] = {}
        self._ref_cache: dict[Path, np.ndarray] = {}
        self._index()
        self.metadata.save()

    # ------------------------------------------------------------------ index
    def _index(self) -> None:
        errorbars: list[Path] = []
        for folder, _sub, files in os.walk(self.data_dir):
            category = next((c for k, c in CHAPTER_CATEGORIES.items() if k in folder),
                            None)
            for fn in files:
                m = _SPECTRUM_RE.match(fn)
                if m:
                    if category is None:
                        log.warning('unclassified material: %s', fn)
                        continue
                    name, sensor, quality, mtype = m.groups()
                    self.records.append(Record(category, name, sensor, quality,
                                               mtype, Path(folder) / fn))
                    continue
                if _ERRORBAR_RE.match(fn):
                    errorbars.append(Path(folder) / fn)
                    continue
                aux = _AUX_RE.match(fn)
                if aux:
                    kind, name = aux.groups()
                    target = (self.sensor_bandpass if kind.startswith('Bandpass')
                              else self.sensor_wavelengths)
                    target.setdefault(name, Path(folder) / fn)
                else:
                    log.debug('skipping unrecognised file: %s', fn)

        # attach errorbars (first name+sensor match, mirroring legacy behaviour)
        by_key: dict[tuple[str, str], int] = {}
        for i, r in enumerate(self.records):
            by_key.setdefault((r.name, r.sensor), i)
        for eb in errorbars:
            m = _ERRORBAR_RE.match(eb.name)
            if not m:
                continue
            idx = by_key.get((m.group(1), m.group(2)))
            if idx is None:
                log.debug('errorbar without spectrum: %s', eb.name)
                continue
            self.records[idx] = replace(self.records[idx], errorbar=eb)

        # attach mineral groups (archive-native: HTMLmetadata MINERAL line,
        # three-tier classify; Minerals chapter only — other chapters have no
        # MINERAL field). Cached in .meta_cache.json after first parse.
        for i, r in enumerate(self.records):
            if r.category != 'Minerals':
                continue
            g = self.metadata.entry(r.meta_filename).get('group', '')
            if g:
                self.records[i] = replace(r, group=g)
        log.info('indexed %d spectra, %d wavelength tables',
                 len(self.records), len(self.sensor_wavelengths))

    # ----------------------------------------------------------------- loading
    def wavelengths(self, sensor_key: str) -> np.ndarray:
        """Shared wavelength axis for a sensor ('ASD' covers all ASD variants)."""
        if sensor_key not in self._wl_cache:
            try:
                path = self.sensor_wavelengths[sensor_key]
            except KeyError:
                raise KeyError(
                    f'no wavelength table for sensor {sensor_key!r}; '
                    f'available: {sorted(self.sensor_wavelengths)}') from None
            self._wl_cache[sensor_key] = pd.read_csv(
                path, skiprows=1, names=['wavelength'])['wavelength'].to_numpy()
        return self._wl_cache[sensor_key]

    def reflectance(self, path) -> np.ndarray:
        """Cached read of one spectrum file."""
        path = Path(path)
        if path not in self._ref_cache:
            self._ref_cache[path] = pd.read_csv(
                path, skiprows=1, names=['ref'])['ref'].to_numpy()
        return self._ref_cache[path]

    def load(self, record: Record) -> Spectrum:
        """Load a spectrum (wavelength table + reflectance, both cached)."""
        return Spectrum(record,
                        self.wavelengths(record.sensor_key),
                        self.reflectance(record.location))

    # ----------------------------------------------------------------- search
    def groups(self) -> list[str]:
        """Distinct mineral groups present in the index (sorted)."""
        return sorted({r.group for r in self.records if r.group})

    def search(self, keyword: str | None = None, *, category: str | None = None,
               sensor=None, name: str | None = None, group=None,
               exclude=None) -> list[Record]:
        """Filter records. `keyword` matches name + mineral metadata fields.

        `group`: mineral group or list of groups, case-insensitive exact
        match on the archive-native group (e.g. 'Mica', 'Chlorite').
        `exclude`: substring or list of substrings — records whose name
        contains any of them are dropped (e.g. exclude=['+', 'low-Al', 'med']
        for the pure-muscovite subset).
        """
        out = self.records
        if category:
            out = [r for r in out if r.category == category]
        if group:
            groups = {group.lower()} if isinstance(group, str) \
                else {g.lower() for g in group}
            out = [r for r in out if r.group.lower() in groups]
        if sensor:
            sensors = {sensor} if isinstance(sensor, str) else set(sensor)
            out = [r for r in out if r.sensor in sensors]
        if name:
            out = [r for r in out if name in r.name]
        if exclude:
            excl = [exclude] if isinstance(exclude, str) else list(exclude)
            out = [r for r in out if not any(e in r.name for e in excl)]
        if keyword:
            kw = keyword.lower()
            def hit(r: Record) -> bool:
                if kw in r.name.lower():
                    return True
                e = self.metadata.entry(r.meta_filename)
                return (kw in e.get('MINERAL_TYPE', '').lower()
                        or kw in e.get('MINERAL', '').lower()
                        or kw in e.get('group', '').lower())
            out = [r for r in out if hit(r)]
            self.metadata.save()
        return out

    def get(self, name: str, sensor: str, exact: bool = False) -> Record | None:
        """First record matching `name` + exact sensor.

        exact=False: substring match on the sample name (legacy behaviour —
        'GDS113' also matches 'GDS113a').
        exact=True: match the sample_id token exactly ('GDS113' won't match
        'GDS113a').
        """
        for r in self.records:
            if r.sensor != sensor:
                continue
            if (r.sample_id == name) if exact else (name in r.name):
                return r
        return None

    def sensor_sampling(self, sensor_key: str,
                        lo: float | None = None, hi: float | None = None) -> float:
        """Median sampling interval (microns) of a sensor's wavelength table.

        Optionally restricted to [lo, hi]. BECK ≈ 0.01 um (10 nm) in the SWIR;
        NIC4/ASD ≈ 0.001 um — the precision gap behind wv2200 uncertainties.
        """
        wl = self.wavelengths(sensor_key)
        if lo is not None and hi is not None:
            wl = wl[(wl >= lo) & (wl <= hi)]
        return float(np.median(np.diff(wl))) if wl.size > 1 else float('nan')

    # ----------------------------------------------------------------- export
    def to_dataframe(self, records=None) -> pd.DataFrame:
        """Legacy-shaped DataFrame (class/name/sensor/quality/type/location/errorbar)."""
        rows = [{
            'class': r.category, 'name': r.name, 'sensor': r.sensor,
            'quality': r.quality, 'type': r.mtype, 'location': str(r.location),
            'errorbar': str(r.errorbar) if r.errorbar else '',
        } for r in (records if records is not None else self.records)]
        return pd.DataFrame(
            rows, columns=['class', 'name', 'sensor', 'quality', 'type',
                           'location', 'errorbar'])
