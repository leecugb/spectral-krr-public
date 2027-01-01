"""HTMLmetadata parsing with a JSON sidecar cache.

Legacy code rewrote poorly-encoded HTML files in place; this module never
mutates the library — it decodes with a fallback chain and caches parsed
results in ``HTMLmetadata/.meta_cache.json``.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)

_TEXT_FIELDS = ('MINERAL_TYPE', 'MINERAL', 'FORMULA', 'SAMPLE_ID',
                'COLLECTION_LOCALITY', 'ORIGINAL_DONOR', 'CURRENT_SAMPLE_LOCATION')
# splib07 HTML uses \r line endings; `.+` matches \r and would swallow the
# whole rest of the file into every field. Stop at \r / \n / '<' instead.
_FIELD_RES = {k: re.compile(k + r':\s*([^\r\n<]+)') for k in _TEXT_FIELDS}
# Case-insensitive: a few pages (e.g. Thuringite_SMR-15) mix lowercase
# </td><td> into composition rows — case-sensitive matching silently DROPPED
# the Al2O3 row (found 2026-08-14, chlorite Phase 0 audit).
# v1.3 chemistry-row parser (2026-08-17 audit, chem_parse_audit.py):
# rows are 4-cell: label / value / unit(wt%|ppm) / formatted formula; the
# row-label cell ("COMPOSITION:"/"COMPOSITION_TRACE:") offsets naive pairing,
# so the regex ANCHORS on an analyte-shaped label cell. Compared with the old
# strict `<TD>label</TD><TD>num</TD>` pattern this additionally captures:
#   - TD attributes / inner whitespace            (format drops)
#   - 'less than x' detection limits  -> oxides_nd (not fabricated numbers)
#   - OCR junk values ('35._50', '.0285')         -> sanitised to floats
#   - COMPOSITION_TRACE element rows (ppm)        -> traces_ppm
#   - duplicate labels (Hectorite F 2.60/2.75)    -> first wins
_CHEM_ROW_RE = re.compile(
    r'<TD[^>]*>\s*([A-Za-z][A-Za-z0-9()+\-±*]{0,11})\s*</TD>\s*'
    r'<TD[^>]*>\s*([^<]*?)\s*</TD>'
    r'(?:\s*<TD[^>]*>\s*([^<]*?)\s*</TD>)?',
    re.IGNORECASE)
_LDL_RE = re.compile(r'^(?:less\s+than|<)\s*(\d+\.?\d*)$', re.IGNORECASE)
_NUM_RE = re.compile(r'^-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$')

# XRF analyte whitelist — the splib07 HTML pages also embed the FULL spectrum
# as <TD>wavelength</TD><TD>value</TD> rows; capturing every <TD>/<TD> pair
# bloated the metadata cache to 41 MB. Only real analytes are kept.
# v1.3: + V2O3 (25 files, garnets) and Li2O (hectorite) — previously dropped.
XRF_ANALYTES = frozenset({
    'SiO2', 'Al2O3', 'Fe2O3', 'FeO', 'MgO', 'CaO', 'Na2O', 'K2O', 'TiO2',
    'P2O5', 'MnO', 'Cr2O3', 'NiO', 'CoO', 'CuO', 'ZnO', 'SrO', 'BaO', 'ZrO2',
    'V2O3', 'Li2O',
    'H2O', 'H2O+', 'H2O-', 'CO2', 'SO3', 'LOI', 'Total', 'C', 'S', 'F', 'Cl',
})
# COMPOSITION_TRACE rows (ppm). Elemental labels only — oxides stay in XRF.
TRACE_ELEMENTS = frozenset({
    'Ag', 'As', 'Au', 'Cd', 'Co', 'Cr', 'Cu', 'Hg', 'Mn', 'Mo', 'Ni', 'Pb',
    'Sb', 'Se', 'Sn', 'Te', 'Tl', 'V', 'Zn',
})

# Bump when the entry schema changes; stale caches are discarded on load.
_CACHE_VERSION = 6
_XRD_BLOCK_RE = re.compile(r'XRD_ANALYSIS:.*END_XRD_ANALYSIS.', re.M | re.S)
_A0_RE = re.compile(r'ao?=(\d+\.\d+)')
_A0_IS_RE = re.compile(r'is (\d+\.\d+)')
_GROUP_FALLBACK_RE = re.compile(r'(\w+)\s*(?:g|G)roup')
# Tier-3 bare-species normalisation: drop parentheticals, then leading cation
# prefixes ('Na-Alunite' -> 'Alunite', 'Ammonium_Smectite' -> 'Smectite').
_PAREN_RE = re.compile(r'\(.*?\)')
_PREFIX_RE = re.compile(
    r'^(?:Ammonium[_-]|Ammonio[_-]|Na-|K-|Ca-|Mg-|Fe-|Li-)')

# Ordered (substring -> group); order mirrors the legacy if/elif chain.
MINERAL_GROUPS: list[tuple[str, str]] = [
    ('Calcite', 'Calcite'), ('Aragonite', 'Aragonite'), ('Illite', 'Illite'),
    ('Beryl', 'Beryl'), ('Kaolinite-Serpentine', 'Kaolinite-Serpentine'),
    ('Talc', 'Talc-Pyrophyllite'), ('Pyrophyllite', 'Talc-Pyrophyllite'),
    ('Titanite', 'Titanite'), ('Serpentine', 'Kaolinite-Serpentine'),
    ('Palygorskite', 'Palygorskite'), ('Muscovite', 'Mica'),
    ('Gypsum', 'Gypsum'), ('Opal', 'Quartz'), ('Quartz', 'Quartz'),
    ('Chert', 'Quartz'), ('Chlorite', 'Chlorite'), ('Prehnite', 'Prehnite'),
    ('Halite', 'Halite'), ('Monazite', 'Monazite'), ('Topaz', 'Topaz'),
    ('Vesuvianite', 'Vesuvianite'), ('Psilomelane', 'Psilomelane'),
    ('Trona', 'Trona'), ('Cuprite', 'Cuprite'), ('Olivine', 'Olivine'),
    ('Vermiculite', 'Vermiculite'), ('Amphibole', 'Amphibole'),
    ('Pyrolusite', 'Rutile'), ('Sepiolite', 'Palygorskite'),
    ('Malachite', 'Malachite'), ('Brucite', 'Brucite'),
    ('Azurite', 'Malachite'), ('Staurolite', 'Staurolite'),
    ('Zircon', 'Zircon'), ('Apatite', 'Apatite'), ('Gibbsite', 'Gibbsite'),
]


def mineral_group(mineral_text: str) -> str:
    """Map a MINERAL: line to a mineral group, '' if unknown.

    Three tiers (v1.3): legacy keyword chain → 'X Group' regex → bare species
    becomes its own group (parentheticals and cation prefixes stripped).
    """
    for key, group in MINERAL_GROUPS:
        if key in mineral_text:
            return group
    m = _GROUP_FALLBACK_RE.search(mineral_text or '')
    if m:
        return m.group(1)
    s = _PAREN_RE.sub('', mineral_text or '').strip()
    s = s.split()[0] if s else ''
    s = _PREFIX_RE.sub('', s).strip('._- ')
    return s


def _decode(raw: bytes) -> str:
    for enc in ('utf-8', 'latin-1'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', errors='replace')


def _chem_value(raw: str) -> float | None:
    """Numeric cell value → float; OCR junk ('35._50', '.0285') sanitised.

    Returns None for empties, annotations ('(as FeO)') and detection limits
    ('less than 0.02') — the caller routes those to oxides_nd instead.
    """
    s = raw.strip().replace('_', '')
    return float(s) if _NUM_RE.match(s) else None


def _parse_html(content: str) -> dict:
    entry: dict = {}
    for key, rx in _FIELD_RES.items():
        m = rx.search(content)
        if m:
            entry[key] = m.group(1).strip()
    entry['group'] = mineral_group(entry.get('MINERAL', ''))
    oxides: dict[str, float] = {}
    traces: dict[str, float] = {}
    nd: dict[str, float] = {}
    for label, value, _unit in _CHEM_ROW_RE.findall(content):
        if label in XRF_ANALYTES:
            target = oxides
        elif label in TRACE_ELEMENTS:
            target = traces
        else:
            continue
        if label in target:
            continue  # duplicate label (e.g. Hectorite F 2.60/2.75): first wins
        v = _chem_value(value)
        if v is None:
            m = _LDL_RE.match(value.strip())
            if m and target is oxides:
                nd[label] = float(m.group(1))
            continue
        target[label] = v
    entry['oxides'] = oxides
    entry['traces_ppm'] = traces      # COMPOSITION_TRACE rows (element, ppm)
    entry['oxides_nd'] = nd           # detection limits: analyte -> '<x' bound
    entry['a0'] = None
    block = _XRD_BLOCK_RE.findall(content)
    if block:
        m = _A0_RE.findall(block[0]) or _A0_IS_RE.findall(block[0])
        if m:
            entry['a0'] = float(m[0])
    return entry


class MetadataStore:
    """Lazy, cached access to per-sample HTML metadata.

    Cache file defaults to ``<metaroot>/.meta_cache.json``; override with
    `cache_path` or the ``USGS_SPLIB_CACHE`` environment variable (useful
    when the library directory is read-only).
    """

    def __init__(self, metaroot, cache_path=None, use_cache: bool = True):
        import os
        self.metaroot = Path(metaroot)
        env = os.environ.get('USGS_SPLIB_CACHE')
        self.cache_path = (Path(cache_path) if cache_path
                           else Path(env) if env
                           else self.metaroot / '.meta_cache.json')
        self.use_cache = use_cache
        self._cache: dict = self._load_cache()
        self._dirty = False
        self._files: list[str] | None = None  # lazy directory index for find_by_name

    def _load_cache(self) -> dict:
        if self.use_cache and self.cache_path.exists():
            try:
                cache = json.loads(self.cache_path.read_text(encoding='utf-8'))
                version = cache.pop('__version__', None)
                if version == _CACHE_VERSION:
                    return cache
                log.info('discarding stale metadata cache (schema v%s)', version)
            except Exception as exc:
                log.warning('ignoring corrupt metadata cache: %s', exc)
        return {}

    def save(self) -> None:
        if self.use_cache and self._dirty:
            payload = {'__version__': _CACHE_VERSION, **self._cache}
            self.cache_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=1),
                encoding='utf-8')
            self._dirty = False

    def entry(self, html_name: str) -> dict:
        """Parsed metadata for one HTML file ('' / {} when missing)."""
        if html_name not in self._cache:
            path = self.metaroot / html_name
            if path.exists():
                self._cache[html_name] = _parse_html(_decode(path.read_bytes()))
            else:
                log.debug('no metadata file: %s', html_name)
                self._cache[html_name] = {}
            self._dirty = True
        return self._cache[html_name]

    def composition(self, html_name: str, oxide: str) -> float | None:
        """XRF oxide value (wt%), None when absent."""
        return self.entry(html_name).get('oxides', {}).get(oxide)

    def traces(self, html_name: str) -> dict:
        """Trace elements (ppm) from COMPOSITION_TRACE rows."""
        return self.entry(html_name).get('traces_ppm', {})

    def detection_limits(self, html_name: str) -> dict:
        """Analytes reported only as 'less than x' -> the bound x."""
        return self.entry(html_name).get('oxides_nd', {})

    def a0(self, html_name: str) -> float | None:
        """XRD cell parameter a0, None when absent."""
        return self.entry(html_name).get('a0')

    def find_by_name(self, name: str) -> str | None:
        """First HTML filename containing `name` (legacy loose lookup).

        The directory listing is indexed once (lazily), so repeated lookups
        are in-memory scans instead of one sorted directory read per call."""
        if self._files is None:
            self._files = sorted(
                f.name for f in self.metaroot.iterdir()
                if f.is_file() and f.suffix.lower() == '.html')
        for fn in self._files:
            if name in fn:
                return fn
        return None
