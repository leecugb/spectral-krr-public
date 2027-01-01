"""RELAB library index + lazy loading.

Root resolution order: ``RelabLibrary(path)`` argument → ``$RELAB``
environment variable → built-in default ``D:/relab``.

First instantiation parses every product label (.xml) once and writes
``<root>/.relab_cache.json``; later starts are a single JSON read.
"""
from __future__ import annotations

import json
import logging
import os
import re
from html import unescape
from pathlib import Path

import numpy as np

from .chemistry import parse_chemistry_csv
from .groups import classify, expand, group_of
from .models import Record, Spectrum

log = logging.getLogger(__name__)

DEFAULT_ROOT = 'D:/relab'
_CACHE_VERSION = 2
_SUBDIRS = ('bdr2', 'bdr3', 'ftir1', 'ftir2')

_SPECLIB_RE = re.compile(r'<speclib:([\w_]+)>([^<]*)</speclib:\1>')
_RECORDS_RE = re.compile(r'<records>(\d+)</records>')
_LID_RE = re.compile(r'<logical_identifier>urn:nasa:pds:relab:data_reflectance:([^:<]+)')


def _parse_label(text: str) -> dict:
    """Extract the speclib metadata block from one PDS4 label."""
    fields: dict[str, str] = {}
    for k, v in _SPECLIB_RE.findall(text):
        v = unescape(v.strip())
        if k in fields:            # repeated tags (e.g. material_subtype):
            fields[k] += '; ' + v  # keep both, semicolon-joined
        else:
            fields[k] = v
    m = _RECORDS_RE.search(text)
    fields['records'] = m.group(1) if m else '0'
    m = _LID_RE.search(text)
    fields['spec_id'] = m.group(1) if m else ''
    return fields


def _record_from(spec_id: str, subdir: str, f: dict) -> Record:
    def fl(key):
        try:
            return float(f.get(key, '') or 0.0)
        except ValueError:
            return 0.0
    return Record(
        spec_id=spec_id,
        subdir=subdir,
        specimen_id=f.get('specimen_id', ''),
        name=f.get('specimen_name', ''),
        material_type=f.get('material_type', ''),
        mineral_type=f.get('mineral_type', ''),
        mineral_subtype=f.get('mineral_subtype', ''),
        rock_type=f.get('rock_type', ''),
        instrument=f.get('instrument_name', ''),
        geometry=f.get('measurement_geometry_type', ''),
        range_nm=(fl('spectral_range_min'), fl('spectral_range_max')),
        records=int(f.get('records', '0') or 0),
        description=f.get('specimen_description', ''),
        collection_location=f.get('specimen_collection_location', ''),
        group=classify(f.get('material_type', ''),
                       f.get('mineral_subtype', ''),
                       f.get('specimen_name', ''),
                       f.get('specimen_description', '')),
    )


class RelabLibrary:
    """Index + lazy access to the RELAB spectral library."""

    def __init__(self, root: str | os.PathLike | None = None,
                 use_cache: bool = True):
        env = os.environ.get('RELAB')
        self.root = Path(root) if root else Path(env) if env else Path(DEFAULT_ROOT)
        if not (self.root / 'data_reflectance').is_dir():
            raise FileNotFoundError(
                f'RELAB data directory not found at {self.root} — pass the '
                f'library root explicitly or set the RELAB environment variable')
        self.use_cache = use_cache
        self.cache_path = self.root / '.relab_cache.json'
        self._records: dict[str, Record] = {}
        self._chem: dict[str, list[dict]] = {}   # specimen_id.lower() -> rows
        self._build_index()

    # ---------------------------------------------------------------- index
    def _build_index(self) -> None:
        if self.use_cache and self.cache_path.exists():
            try:
                cache = json.loads(self.cache_path.read_text(encoding='utf-8'))
                if cache.get('__version__') == _CACHE_VERSION:
                    self._records = {r['spec_id']: self._record_from_cache(r)
                                     for r in cache['records']}
                    log.info('index loaded from cache (%d spectra)',
                             len(self._records))
                    return
                log.info('discarding stale relab cache (schema v%s)',
                         cache.get('__version__'))
            except Exception as exc:
                log.warning('ignoring corrupt relab cache: %s', exc)
        refl = self.root / 'data_reflectance'
        for sub in _SUBDIRS:
            for xml in sorted((refl / sub).glob('*.xml')):
                f = _parse_label(xml.read_text(encoding='utf-8'))
                sid = f.pop('spec_id', '') or xml.stem
                self._records[sid] = _record_from(sid, sub, f)
        self.save()

    @staticmethod
    def _record_from_cache(r: dict) -> Record:
        r = dict(r)
        r['range_nm'] = tuple(r['range_nm'])
        return Record(**r)

    def save(self) -> None:
        if not self.use_cache:
            return
        payload = {
            '__version__': _CACHE_VERSION,
            'records': [{**vars(r), 'range_nm': list(r.range_nm)}
                        for r in self._records.values()],
        }
        self.cache_path.write_text(json.dumps(payload, ensure_ascii=False),
                                   encoding='utf-8')

    # ------------------------------------------------------------- queries
    def __len__(self) -> int:
        return len(self._records)

    def __iter__(self):
        return iter(self._records.values())

    @property
    def records(self) -> list[Record]:
        return list(self._records.values())

    def get(self, spec_id: str) -> Record:
        """Exact lookup by product id ('c01ag0'). KeyError if absent."""
        return self._records[spec_id.lower()]

    def find_by_specimen(self, specimen_id: str) -> list[Record]:
        """All spectra of one specimen (all grain sizes / geometries)."""
        sid = specimen_id.lower()
        return [r for r in self._records.values()
                if r.specimen_id.lower() == sid]

    def search(self, text: str = '', *, material_type: str = '',
               mineral: bool = False, geometry: str = '',
               subdir: str = '', group: str = '') -> list[Record]:
        """Case-insensitive substring search over name / ids / type fields.

        `mineral=True` restricts to material_type == 'Mineral'.
        `group` filters on the precomputed category label ('mica',
        'smectite-vermiculite', 'basalt', 'meteorite-cm', ...); the label
        may hold several ';'-joined groups, membership is token-wise.
        """
        t = text.lower()
        g = group.lower()
        out = []
        for r in self._records.values():
            if material_type and r.material_type.lower() != material_type.lower():
                continue
            if mineral and r.material_type.lower() != 'mineral':
                continue
            if geometry and r.geometry.lower() != geometry.lower():
                continue
            if subdir and r.subdir != subdir:
                continue
            if g and g not in r.group.lower().split(';'):
                continue
            if t:
                hay = ' '.join((r.spec_id, r.specimen_id, r.name,
                                r.material_type, r.mineral_type,
                                r.mineral_subtype, r.rock_type,
                                r.description)).lower()
                if t not in hay:
                    continue
            out.append(r)
        return out

    # ------------------------------------------------------------ taxonomy
    @staticmethod
    def group_of(name: str) -> list[str]:
        """Which mineral groups contain a member appearing in `name`."""
        return group_of(name)

    @staticmethod
    def expand(group: str) -> list[str] | None:
        """Member keywords of a mineral group, None for unknown groups."""
        return expand(group)

    # -------------------------------------------------------------- loading
    def _tab_path(self, rec: Record) -> Path:
        return self.root / 'data_reflectance' / rec.subdir / f'{rec.spec_id}.tab'

    def load(self, rec: Record) -> Spectrum:
        """Load one spectrum: wavelength µm ascending & unique, 0–1 reflectance.

        The first .tab line is a record count, not data. Some files carry
        trailer junk past the declared record count — truncated via
        ``rec.records``. FTIR products converted from wavenumber can contain
        duplicate rounded wavelengths; duplicates are averaged.
        """
        path = self._tab_path(rec)
        data = np.loadtxt(path, skiprows=1,
                          max_rows=rec.records or None, ndmin=2)
        x, y = data[:, 0] / 1000.0, data[:, 1]     # nm -> µm
        order = np.argsort(x, kind='stable')
        x, y = x[order], y[order]
        ux, inv, counts = np.unique(x, return_inverse=True, return_counts=True)
        if ux.size != x.size:                       # duplicate rounding plateaus
            y = np.bincount(inv, weights=y) / counts
            x = ux
        return Spectrum(x, y, rec)

    # ------------------------------------------------------------ chemistry
    def chemistry(self, rec: Record) -> dict | None:
        """Oxide wt% dict for the record's specimen, None when absent.

        A specimen may have several analysed phases; the FIRST row is
        returned (use ``chemistry_rows`` for all of them).
        """
        rows = self.chemistry_rows(rec)
        return rows[0]['oxides'] if rows else None

    def chemistry_rows(self, rec: Record) -> list[dict]:
        """All analysed phase rows for the record's specimen (may be [])."""
        sid = rec.specimen_id.lower()
        if sid not in self._chem:
            base = re.sub(r'-g\d+$', '', sid)
            chem_dir = self.root / 'data_ancillary_chemistry'
            rows: list[dict] = []
            for key in (sid, base):
                p = chem_dir / f'{key}_specimenchemistry.csv'
                if p.exists():
                    rows = parse_chemistry_csv(p.read_text(encoding='utf-8',
                                                           errors='replace'))
                    break
            self._chem[sid] = rows
        return self._chem[sid]

    def composition(self, rec: Record, oxide: str) -> float | None:
        """Single oxide wt% (None when the specimen has no chemistry)."""
        chem = self.chemistry(rec)
        return chem.get(oxide) if chem else None
