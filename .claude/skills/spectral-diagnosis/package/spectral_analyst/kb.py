# -*- coding: utf-8 -*-
"""Load and query the band knowledge base."""
import json
from pathlib import Path

KB_PATH = Path(__file__).resolve().parent.parent / 'band_kb.json'

# Use 1 or 10 nm sensor tolerances and decrease scores linearly with distance.
TOL_FINE = 0.003
TOL_COARSE = 0.010

# Index discrete measured positions only. Preserve interval limits, negative evidence
# and saturated or flat regions in the corpus outside the band-centre index.
INDEXABLE_TYPES = {'band', 'edge', 'peak', 'downturn', 'upturn', 'inflection'}

# Map archive families to Chinese group labels. Composite families can contribute to two groups.
GROUP_EN2CN = {
    'Mica': ['白云母 muscovite'], 'Illite': ['伊利石 illite'],
    'Chlorite': ['绿泥石 chlorite'],
    'Montmorillonite': ['蒙脱石 montmorillonite'],
    'Smectite': ['蒙脱石 montmorillonite', '皂石 saponite'],
    'Kaolinite-Serpentine': ['高岭石 kaolinite', '蛇纹石 serpentine'],
    'Talc-Pyrophyllite': ['滑石 talc', '叶腊石 pyrophyllite'],
    'Calcite': ['方解石 calcite'], 'Aragonite': ['方解石 calcite'],
    'Dolomite': ['白云石 dolomite'], 'Rhodochrosite': ['菱锰矿 rhodochrosite'],
    'Alunite': ['明矾石 alunite'],
    'Hematite': ['赤铁矿 hematite'], 'Nanohematite': ['赤铁矿 hematite'],
    'Goethite': ['针铁矿 goethite'],
    'Olivine': ['橄榄石 olivine'], 'Pyroxene': ['辉石 pyroxene'],
    'Amphibole': ['角闪石 amphibole'], 'Garnet': ['石榴子石 garnet'],
    'Vermiculite': ['蛭石 vermiculite'], 'Malachite': ['孔雀石 malachite'],
}


class BandKB:
    def __init__(self, path=None):
        self.path = Path(path) if path else KB_PATH
        self.data = json.loads(self.path.read_text(encoding='utf-8'))
        self.mechanisms = self.data['mechanism_rules']
        self.entries = self.data['expert_entries']
        self.chemistry = self.data['entry_chemistry']
        self.calibrations = self.data['calibrations']
        self.quality = self.data['quality_rules']
        # Index entries by wavelength.
        self._index = {}
        for e in self.entries:
            if e.get('excluded') or e.get('polarity') == 'absent':
                continue          # Omit excluded samples and negative diagnoses from positive matches.
            if e.get('value_kind', 'discrete') != 'discrete':
                continue          # Retain interval endpoints in the corpus outside the discrete band index.
            if e.get('feature_type', 'band') not in INDEXABLE_TYPES:
                continue
            self._index.setdefault(round(e['wavelength'], 4), []).append(e)

    def mechanism_audit(self):
        """Load per-card mechanism records on demand. Return an empty list when unavailable."""
        if getattr(self, '_mech_audit', None) is None:
            p = self.path.parent / 'mechanism_audit_library.json'
            self._mech_audit = (json.loads(p.read_text(encoding='utf-8'))
                                if p.exists() else [])
        return self._mech_audit

    def library_samples(self):
        """Load the matching reference library on demand. Return an empty list when
        unavailable."""
        if getattr(self, '_lib_samples', None) is None:
            p = self.path.parent / 'sample_parse_library.json'
            self._lib_samples = (json.loads(p.read_text(encoding='utf-8'))['samples']
                                 if p.exists() else [])
        return self._lib_samples

    def mechanism_for(self, wl):
        """Return all mechanism rules covering the wavelength."""
        return [m for m in self.mechanisms if m['band_min'] <= wl <= m['band_max']]

    def near_entries(self, wl, tol=TOL_COARSE, limit=20):
        """Order nearby expert entries by distance."""
        hits = []
        for w, es in self._index.items():
            d = abs(wl - w)
            if d <= tol:
                for e in es:
                    hits.append((d, e))
        hits.sort(key=lambda x: x[0])
        return hits[:limit]

    def chemistry_for(self, entry):
        return self.chemistry.get(entry)

    def calibration_for(self, wl):
        """Return calibration models whose valid ranges include the wavelength."""
        out = []
        for c in self.calibrations:
            lo, hi = c['valid']
            if lo <= wl <= hi:
                out.append(c)
        return out

    def _load_full(self):
        """Load the USGS shape index on demand. Return None if absent."""
        if getattr(self, '_full_loaded', False):
            return self._full_index
        self._full_loaded = True
        self._full_index = {}
        p = self.path.parent / 'usgs_full_bands.json'
        if not p.exists():
            return self._full_index
        data = json.loads(p.read_text(encoding='utf-8'))
        for r in data['bands']:
            self._full_index.setdefault(round(r['center'], 3), []).append(r)
        return self._full_index

    def shape_matches(self, wl, width=None, asym=None, tol=TOL_COARSE):
        """Aggregate shape scores by archive family and map them to local group labels."""
        import math
        idx = self._load_full()
        if not idx:
            return []
        best = {}    # Keep the highest score per English family name.
        for c, rows in idx.items():
            d = abs(wl - c)
            if d > tol:
                continue
            cs = 1.0 - d / tol
            for r in rows:
                s = cs
                if width and r.get('width'):
                    s *= math.exp(-abs(width - r['width']) / (width + 0.01))
                if asym is not None and r.get('asymmetry') is not None:
                    s *= math.exp(-abs(asym - r['asymmetry']) / 0.6)
                g = r.get('group') or ''
                if s > best.get(g, 0.0):
                    best[g] = s
        out = {}
        for eng, s in best.items():
            for cn in GROUP_EN2CN.get(eng, []):
                out[cn] = max(out.get(cn, 0.0), s)
        return [(s, cn) for cn, s in sorted(out.items(), key=lambda x: -x[1])]

    def quality_hits(self, text):
        """Find quality rules triggered by the text."""
        return [q for q in self.quality
                if q['id'].startswith('blacklist') and q['id'].split('_')[1] in text]

    def group_prior_for(self, wl):
        """List groups whose diagnostic ranges contain the wavelength."""
        out = []
        for g, bands in self.data.get('group_bands', {}).items():
            for lo, hi in bands:
                if lo <= wl <= hi:
                    out.append(g)
                    break
        return out

    def candidate_scores(self, wl, tol=TOL_COARSE):
        """Map entries to score, distance and original record for one band."""
        scores = {}
        for d, e in self.near_entries(wl, tol=tol):
            s = max(0.0, 1.0 - d / tol)   # Distance weight in [0, 1].
            scores.setdefault(e['entry'], (0.0, 9.9, e))
            prev = scores[e['entry']]
            scores[e['entry']] = (prev[0] + s, min(prev[1], d), e)
        return scores
