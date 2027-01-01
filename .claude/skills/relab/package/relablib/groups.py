"""Category mapping for RELAB records (mineral groups + rock classes).

Mineral groups reuse the RRUFF taxonomy table (``groups.json``, vendored
from ecospeclib — same master) plus a RELAB-specific ``RELAB_OVERLAY``
filling gaps found during the 2026-08 inventory scan (smectite/illite/
ferrihydrite/troilite/... are absent from the RRUFF table).

Rocks carry no mineral fields in RELAB labels; ``rock_group`` classifies
from name + description: meteorites (Antarctic codes, class parentheses
like ``(CM2)``, description keywords), lunar returns (Apollo 5-digit
sample numbers), terrestrial rock-name keywords. Measured coverage
(2026-08-11, 8388 Rock records): 92% assigned, residual is opaque lab
codes (CN-9a, RP 017A, ...).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

_DATA = Path(__file__).with_name('groups.json')

# ecospeclib master overlay (chlorite gap-fill), kept in sync manually.
_OVERLAY: dict[str, list[str]] = {
    'chlorite': ['daphnite', 'ripidolite', 'pennine', 'penninite',
                 'thuringite', 'sudoite', 'amesite', 'nimite',
                 'diabantite', 'brunsvigite', 'sheridanite', 'prochlorite'],
}

# RELAB-specific gap-fill (2026-08-11 inventory scan of 7960 Mineral
# records; RRUFF table alone covered 70.7%).
RELAB_OVERLAY: dict[str, list[str]] = {
    'mica': ['biotite', 'celadonite', 'illite', 'lepidolite', 'zinnwaldite'],
    'smectite-vermiculite': ['smectite', 'saponite', 'ferrosaponite',
                             'hectorite', 'sauconite'],
    'kaolinite': ['halloysite', 'dickite', 'nacrite'],
    'calcite': ['mg-carbonate', 'fe-carbonate', 'fe/mg-carbonate'],
    'epsomite': ['magnesium sulfate'],
    'troilite': ['troilite'],
    'wustite': ['wustite'],
    'graphite': ['graphite', 'carbon'],
    'trona': ['trona'],
    'thermonatrite': ['thermonatrite', 'natron'],
    'gaylussite': ['gaylussite'],
    'roemerite': ['roemerite'],
    'ferrihydrite': ['ferrihydrite'],
    'imogolite': ['imogolite'],
    'nitratine': ['nitratine', 'sodium nitrate'],
    'hydrophilite': ['hydrophilite', 'calcium chloride'],
    'kieserite': ['kieserite', 'szomolnokite', 'monohydrated sulfate',
                  'monohydrate'],
}


def _load() -> dict[str, list[str]]:
    raw = json.loads(_DATA.read_text(encoding='utf-8'))
    groups: dict[str, set[str]] = {}
    for key, members in raw.items():
        k = key.strip().lower()
        groups.setdefault(k, set()).update(m.strip().lower() for m in members)
    for table in (_OVERLAY, RELAB_OVERLAY):
        for k, extra in table.items():
            groups.setdefault(k, set()).update(extra)
    for k in groups:
        groups[k].add(k)          # the group keyword itself always matches
    return {k: sorted(v) for k, v in groups.items()}


GROUPS: dict[str, list[str]] = _load()


def expand(group: str) -> list[str] | None:
    """Member keywords of a mineral group, or None for unknown groups."""
    return GROUPS.get(group.strip().lower())


def group_of(name: str) -> list[str]:
    """Reverse lookup: which groups contain a member appearing in `name`."""
    n = name.strip().lower()
    return sorted(k for k, members in GROUPS.items()
                  if any(m in n for m in members))


# ------------------------------------------------------------------- rocks
_ANT = re.compile(
    r'^(ALHA?|EETA?|MIL|LAP|QUE|GRO|LEW|PCA|MAC|DOM|GRA|LAR|MET|SCO|'
    r'DHO(FAR)?|NWA|Y-?|RA(V|N)?|TIL|GEO|PRE|RKP|WIS|MBRA)\s*\d', re.I)
_MET_DESC = re.compile(
    r'meteorite|chondrite|achondrite|shergottite|nakhlite|chassignite|'
    r'ureilite|aubrite|eucrite|howardite|diogenite|pallasite|mesosiderite|'
    r'angrite|brachinite|acapulcoite|lodranite|winonaite', re.I)
_MET_NAME = re.compile(
    r'murchison|allende|orgueil|tagish|almahata|tsarev|millbillillie|'
    r'esquel|migei|olivenza|alta.?ameem|mundrabilla|vigarano|mokoia|'
    r'karoonda|nakhla|shergotty|chassigny|vaca muerta|kaidun|efremovka|'
    r'fukang|imilac|sikhote|canyon diablo|gibeon|henbury|campo del cielo|'
    r'peekskill|lost city|innisfree|aubrite|ureilite|eucrite|howardite|'
    r'diogenite|pallasite|angrite', re.I)
# class code: '(CM2)' in name, or bare 'CM2' / 'H3.8' in description
_CLS_PAR = re.compile(
    r'\((CI|CM|CO|CV|CR|CH|CB|CK|C2|C3|H|L|LL|EH|EL|E|R|K|OC|HED)[\d., ]', re.I)
_CLS_BARE = re.compile(
    r'\b(CI|CM|CO|CV|CR|CH|CB|CK|LL|EH|EL|H|L|E|R|K)\s?\d(\.\d)?\b', re.I)
_APOLLO = re.compile(r'^(1[0-9]{4}|[67][0-9]{4})([,\s<]|$)')
_LUNAR = re.compile(r'lunar|luna\s*\d|apollo', re.I)
_TERRESTRIAL = ['basalt', 'gabbro', 'obsidian', 'granite', 'rhyolite',
    'andesite', 'dacite', 'sandstone', 'limestone', 'shale', 'coal',
    'peridotite', 'harzburgite', 'dunite', 'anorthosite', 'breccia', 'tuff',
    'marble', 'schist', 'gneiss', 'trachyte', 'phonolite', 'komatiite',
    'diabase', 'diorite', 'dolerite', 'syenite', 'pumice', 'ash', 'laterite',
    'bauxite', 'granodiorite', 'tonalite', 'pyroxenite', 'lherzolite',
    'wehrlite', 'clay', 'soil', 'till', 'loess', 'travertine', 'dolomite',
    'evaporite', 'chert', 'troctolite', 'conglomerate', 'siltstone',
    'mudstone', 'arkose', 'graywacke', 'quartzite', 'amphibolite',
    'eclogite', 'serpentinite', 'nephelinite', 'carbonatite', 'kimberlite',
    'lamprophyre', 'pegmatite', 'impact', 'suevite', 'tektite', 'moldavite',
    'slag', 'concrete', 'brick', 'asphalt', 'volcanic', 'vulcano', 'norite',
    'anorthosit', 'granophyre', 'serpentinized', 'pseudotachylyte']
_ALIASES = {'impact': 'impactite', 'vulcano': 'volcanic',
            'anorthosit': 'anorthosite', 'ash': 'volcanic ash',
            'serpentinized': 'serpentinite'}


def rock_group(name: str, description: str = '') -> str | None:
    """Classify one Rock record from name (+ description), None if opaque."""
    nm_l, ds_l = name.lower(), description.lower()
    if (_MET_DESC.search(description) or _ANT.match(name)
            or _MET_NAME.search(nm_l) or 'meteorite' in nm_l):
        if _LUNAR.search(description) and 'meteorite' in ds_l:
            return 'meteorite-lunar'
        if ('mars' in nm_l or 'shergott' in ds_l or 'nakhl' in ds_l
                or 'chassign' in ds_l):
            return 'meteorite-mars'
        m = (_CLS_PAR.search(name) or _CLS_PAR.search(description)
             or _CLS_BARE.search(description))
        if m:
            return 'meteorite-' + m.group(1).lower()
        for kw in ('iron', 'pallasite', 'eucrite', 'howardite', 'diogenite',
                   'aubrite', 'ureilite', 'mesosiderite', 'angrite'):
            if kw in ds_l or kw in nm_l:
                return 'meteorite-' + kw
        if 'chondrite' in ds_l:
            return 'meteorite-chondrite'
        return 'meteorite'
    if _APOLLO.match(name) or _LUNAR.search(name) or _LUNAR.search(description):
        return 'lunar'
    for kw in _TERRESTRIAL:
        if kw in nm_l:
            return _ALIASES.get(kw, kw)
    for kw in _TERRESTRIAL:                  # description fallback
        if kw in ds_l:
            return _ALIASES.get(kw, kw)
    return None


def classify(material_type: str, mineral_subtype: str, name: str,
             description: str = '') -> str:
    """One record's category label ('' when unclassifiable).

    Mineral → ';'-joined RRUFF groups ('clay' dropped when a more specific
    group co-occurs — RRUFF's 'clay' is a catch-all). Rock → rock_group.
    Other material types → best-effort name lookup.
    """
    mt = (material_type or '').lower()
    if mt == 'rock':
        return rock_group(name, description) or ''
    st = (mineral_subtype or '').replace(';', ' ').strip()
    groups = group_of(st) if st else []
    if not groups:
        groups = group_of(name)
    if not groups and description:
        # many RELAB specimens carry the species only in the description
        # (e.g. muscovite SR-JFM-071: name 'WAR-5474', subtype empty)
        groups = group_of(description)
    if 'clay' in groups and len(groups) > 1:
        groups.remove('clay')
    return ';'.join(groups)
