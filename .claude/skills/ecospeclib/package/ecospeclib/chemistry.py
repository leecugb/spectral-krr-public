"""Chemistry extraction from ECOSTRESS ancillary files.

Ancillary files embed an oxide table in free text, e.g.::

    Chemistry:  Microprobe analysis by W.I. Ridley, USGS, showed good
    Fo91 composition:

    SiO2\t40.60
    TiO2\t0.14
    ...
    Total\t99.94

Parsing is whitelist-based: only known oxide/analyte keys are captured,
free text is never mistaken for data.
"""
from __future__ import annotations

import re
from pathlib import Path

# Oxide / analyte whitelist (wt% table entries seen in ECOSTRESS ancillary files)
# v1.3: + Total (332 files!), B2O3, MnO2, PPC (perte par calcination ≈ LOI,
# French-source whole-rock tables, e.g. ap-936 series).
ANALYTES = frozenset({
    'SiO2', 'TiO2', 'Al2O3', 'Fe2O3', 'FeO', 'MnO', 'MgO', 'CaO',
    'Na2O', 'K2O', 'P2O5', 'Cr2O3', 'NiO', 'H2O', 'H2O+', 'H2O-',
    'CO2', 'SO3', 'LOI', 'FeOT', 'V2O5', 'BaO', 'SrO', 'ZrO2', 'CuO',
    'ZnO', 'PbO', 'Cl', 'F', 'S', 'C',
    'Total', 'B2O3', 'MnO2', 'PPC',
})

# Elemental wt% tables (XRF reported as elements, e.g. the 22-file Jordan
# basalt ba12/ba14 series: 'Al 7.2', 'Mg >5'). Kept SEPARATE from oxides —
# mixing element wt% into an oxide dict silently corrupts stoichiometry.
ELEMENTS = frozenset({
    'Si', 'Al', 'Fe', 'Ca', 'K', 'Mg', 'Na', 'P', 'Ti', 'Mn', 'Cr', 'Ni',
    'V', 'Cu', 'Zn', 'Ba', 'Sr', 'Zr', 'Pb', 'Mo', 'Co', 'Ag', 'As', 'Sb',
    'Hg', 'Tl',
})

# v1.3 row pattern: value cell may be a number, '<0.02' / '>5' bound, or
# 'trace' — all three were silently dropped by the numeric-only v1.2 regex
# (audit 2026-08-17: ~330 detection-limit rows library-wide).
_ROW_RE = re.compile(r'^\s*([A-Za-z][A-Za-z0-9+\-]{0,5})\s*[ \t]+\$?(\S+)\s*$')
_NUM_RE = re.compile(r'^-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$')
_LDL_RE = re.compile(r'^<\s*(\d+\.?\d*)$')
_GT_RE = re.compile(r'^>\s*(\d+\.?\d*)$')

# OCR / typo aliases seen in legacy ancillary tables (digit-0 for letter-O etc.)
# v1.3 additions from the library-wide audit: TOTAL caps variant, Na2 truncation
# (basalt_h9/h10 glass tables), 0-for-O and 3-for-O misreads.
_ALIASES = {
    'FeTO3': 'Fe2O3',   # total iron as Fe2O3 (clinochl_2, clinochlore_1, ...)
    'Mg0': 'MgO',
    'Ca0': 'CaO',
    'Na20': 'Na2O',
    'K20': 'K2O',
    'TOTAL': 'Total',
    'Na2': 'Na2O',      # truncated label in basalt glass tables
    'Al203': 'Al2O3',
    'Si02': 'SiO2',
    'Ti02': 'TiO2',
    'Mn0': 'MnO',
    'Fe0': 'FeO',
    'Fe203': 'Fe2O3',
    'Fe3O3': 'Fe2O3',   # double misread (2->3)
    'Ba0': 'BaO',
    'H20+': 'H2O+',
    'H20-': 'H2O-',
}


def parse_chemistry_full(text: str) -> dict:
    """Full chemistry extraction (v1.3): oxides + bounds + elements + blocks.

    Returns a dict with keys:
      oxides        wt% table, first-wins across duplicate labels/blocks
      oxides_nd     'K2O <0.02' style detection limits -> the bound value
      oxides_trace  labels reported only as 'trace'
      elements_wt   elemental wt% tables (kept apart from oxides)
      elements_bound  'Mg >5' style bounds in element tables -> ('>', 5.0)
      blocks        per-analysis tables in file order:
                    [{'context': 'Glass composition was:', 'oxides': {...}}, ...]
                    (basalt_h9/h10 carry a glass probe table AND a whole-rock
                    table; oxides above = first block, blocks preserves both)
    """
    oxides: dict[str, float] = {}
    nd: dict[str, float] = {}
    trace: list[str] = []
    elements: dict[str, float] = {}
    ebound: dict[str, tuple[str, float]] = {}
    blocks: list[dict] = []
    last_text = ''
    for line in text.splitlines():
        m = _ROW_RE.match(line)
        if not m:
            if line.strip():
                last_text = line.strip()[:80]
            continue
        key = _ALIASES.get(m.group(1), m.group(1))
        raw = m.group(2)
        if key not in ANALYTES and key not in ELEMENTS:
            if line.strip():
                last_text = line.strip()[:80]
            continue
        if not blocks or blocks[-1]['context'] != last_text:
            blocks.append({'context': last_text, 'oxides': {}})
        if key in ELEMENTS and key not in ANALYTES:
            if _NUM_RE.match(raw):
                elements.setdefault(key, float(raw))
            else:
                g = _GT_RE.match(raw) or _LDL_RE.match(raw)
                if g:
                    ebound.setdefault(key, ('>' if raw.startswith('>') else '<',
                                            float(g.group(1))))
            continue
        if _NUM_RE.match(raw):
            oxides.setdefault(key, float(raw))
            blocks[-1]['oxides'].setdefault(key, float(raw))
        elif raw.lower() == 'trace':
            if key not in trace:
                trace.append(key)
        else:
            d = _LDL_RE.match(raw)
            if d:
                nd.setdefault(key, float(d.group(1)))
    return {'oxides': oxides, 'oxides_nd': nd, 'oxides_trace': trace,
            'elements_wt': elements, 'elements_bound': ebound,
            'blocks': blocks}


def parse_chemistry(text: str) -> dict[str, float]:
    """Extract the oxide wt% table from ancillary text.

    v1.3: first block's table (legacy behaviour), but with the expanded
    whitelist (Total/B2O3/MnO2/PPC) and OCR aliases applied. Use
    parse_chemistry_full() for detection limits / element tables / blocks.
    """
    return parse_chemistry_full(text)['oxides']


def parse_mineral_line(text: str) -> str | None:
    """The 'Mineral:' identification line, when present."""
    m = re.search(r'^Mineral:\s*(.+?)\s*$', text, re.M)
    return m.group(1) if m else None


# --- structural-formula parsing -------------------------------------------
# Some ancillary files carry no oxide table but a probe-derived formula:
#   Chemical Analysis: formula derived by electron microprobe
#   (Mg_2.77Fe_1.92Mn_0.01Cr_0.01Al_1.28)(Si_2.73Al_1.27)O_10(OH)_8

_SITE_RE = re.compile(r'\(([^()]*)\)\s*\(([^()]*)\)\s*O_?(\d+)')
_ELEM_RE = re.compile(r'([A-Z][a-z]?)_(\d+(?:\.\d+)?)')


def parse_formula(text: str) -> dict[str, float] | None:
    """Parse a chlorite-style structural formula from ancillary text.

    Returns merged octahedral+tetrahedral apfu dict, e.g.
    ``{'Mg': 2.77, 'Fe': 1.92, 'Al': 2.55, 'Si': 2.73, ...}``,
    or None when no ``(oct)(tet)O_n`` pattern is present.
    """
    m = _SITE_RE.search(text)
    if not m:
        return None
    out: dict[str, float] = {}
    for site in (m.group(1), m.group(2)):
        for elem, val in _ELEM_RE.findall(site):
            out[elem] = out.get(elem, 0.0) + float(val)
    return out or None


def fe_mg_ratio(apfu: dict[str, float]) -> float | None:
    """Molar Fe/(Fe+Mg) from an apfu dict (octahedral occupancy proxy)."""
    fe, mg = apfu.get('Fe', 0.0), apfu.get('Mg', 0.0)
    return fe / (fe + mg) if fe + mg > 0 else None


def read_text(path: Path) -> str:
    """Encoding-tolerant read (legacy files mix cp1252/latin-1 bytes)."""
    raw = Path(path).read_bytes()
    for enc in ('utf-8', 'cp1252', 'latin-1'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('latin-1', errors='replace')
