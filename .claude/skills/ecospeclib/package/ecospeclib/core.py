"""Library index, search and lazy loading for the ECOSTRESS/ASTER library."""
from __future__ import annotations

import io
import json
import os
import re
from pathlib import Path

import numpy as np

from .chemistry import parse_chemistry_full, parse_formula, read_text
from .groups import expand as _expand_group
from .models import Record, Spectrum

CACHE_VERSION = 3
CACHE_NAME = '.eco_cache.json'

CATEGORIES = ('mineral', 'soil', 'vegetation', 'manmade', 'water',
              'meteorites', 'nonphotosyntheticvegetation', 'rock')

_FILE_RE = re.compile(
    r'^(mineral|soil|vegetation|manmade|water|meteorites'
    r'|nonphotosyntheticvegetation|rock)\..*?spectrum\.txt$')
_HEADER_RE = re.compile(r'^([^:]+):\s*(.*)$')

DEFAULT_PATH = 'D:/ecospeclib-all'

# header key -> Record field
_FIELDS = {
    'Name': 'name', 'Sample No.': 'sample_no', 'Class': 'mclass',
    'Subclass': 'subclass', 'Particle Size': 'grain',
    'Wavelength Range': 'wrange', 'Owner': 'owner',
    'Instrument': 'instrument', 'Measurement': 'measurement',
}


def _parse_header(text: str) -> dict[str, str]:
    """key:value lines up to the blank line that precedes the data block."""
    out = {}
    for line in text.splitlines():
        if not line.strip():
            break
        m = _HEADER_RE.match(line)
        if m:
            out[m.group(1).strip()] = m.group(2).strip()
    return out


class EcoLibrary:
    """Index of an ECOSTRESS/ASTER spectral-library directory.

    Path resolution order: constructor arg -> $ECOSPECLIB -> D:/ecospeclib-all.
    The header index is cached in <root>/.eco_cache.json (sidecar, schema v1).
    """

    def __init__(self, path: str | os.PathLike | None = None):
        root = Path(path or os.environ.get('ECOSPECLIB', DEFAULT_PATH))
        if not root.is_dir():
            raise FileNotFoundError(
                f'ecospeclib data directory not found: {root}\n'
                'Pass the path explicitly or set the ECOSPECLIB environment variable.')
        self.root = root
        self._cache_path = root / CACHE_NAME
        self.records: list[Record] = []
        self._chem_cache: dict[str, dict[str, float]] = {}
        self._build_index()

    # ------------------------------------------------------------- indexing
    def _build_index(self) -> None:
        cached = self._read_cache()
        files = sorted(f for f in os.listdir(self.root) if _FILE_RE.match(f))
        if cached is not None and cached.get('files') == files:
            for entry in cached['records']:
                self.records.append(self._record_from_dict(entry))
            self._chem_cache = cached.get('chemistry', {})
            return
        for fname in files:
            text = read_text(self.root / fname)
            header = _parse_header(text)
            anc = self.root / fname.replace('spectrum.txt', 'ancillary.txt')
            self.records.append(Record(
                category=fname.split('.')[0],
                name=header.get('Name', fname),
                sample_no=header.get('Sample No.', ''),
                mclass=header.get('Class', ''),
                subclass=header.get('Subclass', ''),
                grain=header.get('Particle Size', '').lower(),
                wrange=header.get('Wavelength Range', '').lower(),
                owner=header.get('Owner', ''),
                instrument=header.get('Instrument', fname.rsplit('.', 3)[-3]
                                      if fname.count('.') >= 3 else ''),
                measurement=header.get('Measurement', ''),
                location=self.root / fname,
                ancillary=anc if anc.is_file() else None,
            ))
        self._save(files)

    def _read_cache(self) -> dict | None:
        try:
            data = json.loads(self._cache_path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            return None
        return data if data.get('__version__') == CACHE_VERSION else None

    def _save(self, files: list[str]) -> None:
        payload = {
            '__version__': CACHE_VERSION,
            'files': files,
            'records': [self._record_to_dict(r) for r in self.records],
            'chemistry': self._chem_cache,
        }
        try:
            self._cache_path.write_text(json.dumps(payload), encoding='utf-8')
        except OSError:
            pass  # read-only library dir: cache is an optimisation, not a requirement

    def save(self) -> None:
        """Persist chemistry gathered since indexing (call after bulk queries)."""
        files = sorted(f for f in os.listdir(self.root) if _FILE_RE.match(f))
        self._save(files)

    def _record_to_dict(self, r: Record) -> dict:
        return dict(category=r.category, name=r.name, sample_no=r.sample_no,
                    mclass=r.mclass, subclass=r.subclass, grain=r.grain,
                    wrange=r.wrange, owner=r.owner, instrument=r.instrument,
                    measurement=r.measurement,
                    location=r.location.name,
                    ancillary=r.ancillary.name if r.ancillary else None)

    def _record_from_dict(self, d: dict) -> Record:
        return Record(
            category=d['category'], name=d['name'], sample_no=d['sample_no'],
            mclass=d['mclass'], subclass=d['subclass'], grain=d['grain'],
            wrange=d['wrange'], owner=d['owner'], instrument=d['instrument'],
            measurement=d['measurement'],
            location=self.root / d['location'],
            ancillary=(self.root / d['ancillary']) if d['ancillary'] else None)

    # -------------------------------------------------------------- search
    def search(self, keyword: str | None = None, *,
               category: str | None = None,
               name: str | None = None,
               sample: str | None = None,
               grain: str | None = None,
               wrange: str | None = None,
               owner: str | None = None,
               mclass: str | None = None,
               group: str | None = None,
               exclude: list[str] | None = None) -> list[Record]:
        """Filter records. `keyword` matches Name across ALL categories
        (unlike the legacy ecosplib.search, which stopped at the first
        category with a hit). `group` expands a mineral-group name
        (RRUFF taxonomy + curated overlay, see groups.py) into its member
        keywords — 'pyroxene' also matches augite/diopside/... records."""
        out = self.records
        if category:
            out = [r for r in out if r.category == category.lower()]
        if mclass:
            out = [r for r in out if r.mclass.lower() == mclass.lower()]
        if grain:
            out = [r for r in out if r.grain == grain.lower()]
        if wrange:
            out = [r for r in out if r.wrange == wrange.lower()]
        if owner:
            out = [r for r in out if r.owner.lower() == owner.lower()]
        if keyword:
            kw = keyword.lower()
            out = [r for r in out if kw in r.name.lower()]
        if group:
            members = _expand_group(group)
            if members is None:
                raise KeyError(f'unknown mineral group: {group!r} '
                               '(see ecospeclib.groups.GROUPS for valid keys)')
            out = [r for r in out
                   if any(m in r.name.lower() for m in members)]
        if name:
            out = [r for r in out if r.name.lower() == name.lower()]
        if sample:
            out = [r for r in out if r.sample_id == sample.lower().replace('.', '_')]
        if exclude:
            out = [r for r in out
                   if not any(e.lower() in r.name.lower() for e in exclude)]
        return out

    def get(self, sample: str, grain: str | None = None,
            wrange: str | None = None, exact: bool = True) -> Record | None:
        """Single record by sample number; exact matches the sample_id token
        (olivine_1 must not match olivine_10/11/12/13)."""
        cands = self.search(sample=sample if exact else None,
                            keyword=None if exact else sample,
                            grain=grain, wrange=wrange)
        if not cands and exact:  # fall back to substring on sample_no
            sid = sample.lower().replace('.', '_')
            cands = [r for r in self.records if sid in r.sample_id]
        return cands[0] if cands else None

    # --------------------------------------------------------------- loading
    def load(self, record: Record) -> Spectrum:
        """Read the data block: two tab-separated columns, wavelength
        descending in the file. Returned ascending, reflectance as 0–1."""
        text = read_text(record.location)
        lines = text.splitlines()
        blank = next((i for i, ln in enumerate(lines) if not ln.strip()), None)
        if blank is None:
            raise ValueError(
                f'no header/data separator (blank line) in {record.location.name}')
        block = '\n'.join(ln for ln in lines[blank + 1:] if ln.strip())
        data = np.loadtxt(io.StringIO(block), ndmin=2)   # C fast path (numpy>=1.23)
        x, y = data[:, 0], data[:, 1]
        order = np.argsort(x)                    # ascending wavelength
        header = _parse_header(text)
        if 'percent' in header.get('Y Units', '').lower():
            y = y / 100.0                        # unify with usgs_splib (0–1)
        return Spectrum(record=record, wavelength=x[order], reflectance=y[order])

    # ------------------------------------------------------------- chemistry
    def chemistry_full(self, record: Record) -> dict | None:
        """Full chemistry extraction (v1.3, cached): dict with keys
        oxides / oxides_nd ('<x' detection limits) / oxides_trace /
        elements_wt / elements_bound ('Mg >5' -> ('>', 5.0)) / blocks
        (per-analysis tables, e.g. basalt_h10 glass vs whole-rock).
        Returns None when the record has no ancillary file."""
        if record.ancillary is None:
            return None
        key = 'full:' + record.ancillary.name
        if key not in self._chem_cache:
            self._chem_cache[key] = parse_chemistry_full(
                read_text(record.ancillary))
        full = self._chem_cache[key]
        for k, v in full.get('elements_bound', {}).items():
            if not isinstance(v, tuple):      # JSON cache round-trip -> list
                full['elements_bound'][k] = tuple(v)
        return full

    def chemistry(self, record: Record) -> dict[str, float] | None:
        """Oxide wt% dict from the sibling ancillary file (cached).

        v1.3: first analysis block, with Total/B2O3/MnO2/PPC whitelisted
        and OCR aliases (Na2->Na2O, Al203->Al2O3, ...) applied. Detection
        limits and element tables are NOT mixed in — see chemistry_full()."""
        full = self.chemistry_full(record)
        if full is None:
            return None
        return full['oxides'] or None

    def composition(self, record: Record, oxide: str) -> float | None:
        """Single oxide wt%, e.g. composition(rec, 'MgO')."""
        chem = self.chemistry(record)
        return chem.get(oxide) if chem else None

    def formula(self, record: Record) -> dict[str, float] | None:
        """Structural-formula apfu dict from the ancillary file, e.g.
        {'Mg': 2.77, 'Fe': 1.92, 'Al': 2.55, 'Si': 2.73} for ps-12a.
        Returns None when the ancillary carries an oxide table instead."""
        if record.ancillary is None:
            return None
        key = 'formula:' + record.ancillary.name
        if key not in self._chem_cache:
            parsed = parse_formula(read_text(record.ancillary))
            self._chem_cache[key] = parsed if parsed is not None else {}
        return self._chem_cache[key] or None

    # ------------------------------------------------------------------ misc
    def summary(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in self.records:
            out[r.category] = out.get(r.category, 0) + 1
        return out
