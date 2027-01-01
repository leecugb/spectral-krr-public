# -*- coding: utf-8 -*-
"""Compare complete samples by leave-one-out nearest-neighbour retrieval. Keep this ranking
separate from the sum of individual band scores."""
from __future__ import annotations

from .semantic_features import modifier_scores

INDEXABLE = {'band', 'edge', 'peak', 'downturn', 'upturn', 'inflection'}
MOD_CANDIDATES = ('broad', 'narrow', 'strong', 'weak', 'sharp', 'symmetrical')


def usable(f) -> bool:
    """Select valid, retained, discrete and positive features of an indexable type."""
    return (f.get('status') == 'ok' and not f.get('excluded')
            and f.get('polarity') != 'absent'
            and f.get('value_kind', 'discrete') == 'discrete'
            and f.get('feature_type', 'band') in INDEXABLE)


def sample_vector(features) -> list:
    """Represent each reference feature by centre, weight, type, width and modifiers."""
    out = []
    for f in features:
        if not usable(f):
            continue
        v = f.get('vector') or {}
        c = (v.get('cr_band_pos') or v.get('band_pos') or v.get('center')
             or f.get('wavelength'))
        if c is None:
            continue
        d = v.get('cr_depth') or v.get('depth') or 0.02
        out.append((c, max(0.005, min(1.0, d)),
                    f.get('feature_type') or 'band',
                    v.get('width'),
                    tuple(f.get('modifiers') or ())))
    return out


def query_modifiers(width, depth):
    """Propose descriptors with scores of at least 0.7 using measured widths and depths."""
    scores = modifier_scores({'width': width, 'depth': depth}, list(MOD_CANDIDATES))
    return tuple(m for m, d in scores.items() if (d['score'] or 0) >= 0.7)


def bands_vector(bands, mode='semantic') -> list:
    """Add computed modifiers to the query bands used for candidate ranking."""
    out = []
    for b in bands:
        c = b.get('center')
        if c is None:
            continue
        d = b.get('depth') or 0.02
        w = max(0.005, min(1.0, d))
        width = b.get('width')
        mods = b.get('modifiers')
        if mods is None:
            mods = query_modifiers(width, w) if mode == 'semantic' else ()
        out.append((c, w, b.get('feature_type') or 'band', width, tuple(mods)))
    return out


def coverage(q, s, tol: float, mode='semantic') -> float:
    """Compute weighted coverage of the query by the sample using position, geometry or
    semantic evidence."""
    total = sum(w for _, w, *_ in q)
    if not total or not s:
        return 0.0
    import math
    matched = 0.0
    for c, w, ftype, width, mods in q:
        best = 0.0
        for sc, _sw, stype, swidth, smods in s:
            d = abs(c - sc)
            if d > tol:
                continue
            score = 1 - d / tol
            if mode != 'pos':
                if ftype != stype:
                    score *= 0.65
                if width and swidth:
                    score *= math.exp(-abs(width - swidth) / max(width, swidth, 0.02))
                if mode == 'semantic' and mods and smods:
                    inter = len(set(mods) & set(smods))
                    if inter:
                        score *= 1 + 0.15 * inter / len(set(mods) | set(smods))
            best = max(best, score)
        matched += w * best
    return matched / total


def rank_similar(bands, samples, tol: float = 0.02, exclude=None, topn: int = 5,
                 mode: str = 'semantic'):
    """Rank groups by the best matching sample. Use exclude_entry to leave out the query
    record."""
    q = bands_vector(bands, mode=mode)
    if not q:
        return []
    excluded = {exclude} if isinstance(exclude, str) else set(exclude or ())
    best = {}
    for s in samples:
        entry = s.get('entry')
        if entry in excluded:
            continue
        truth_groups = [g for g in (s.get('groups') or []) if g]
        if not truth_groups:
            continue
        v = sample_vector(s.get('features') or [])
        if not v:
            continue
        cq = coverage(q, v, tol, mode)     # Measure how much of the query the candidate covers.
        if cq <= 0:
            continue
        cs = coverage(v, q, tol, mode)     # Check reverse coverage to penalize overly broad candidates.
        f1 = 2 * cq * cs / (cq + cs) if (cq + cs) else 0.0
        for g in truth_groups:
            if f1 > best.get(g, (0.0, None, 0.0, 0.0))[0]:
                best[g] = (f1, entry, cq, cs)
    ranked = [{'group': g, 'score': round(f1, 4), 'best_entry': entry,
               'coverage_query': round(cq, 4), 'coverage_candidate': round(cs, 4)}
              for g, (f1, entry, cq, cs) in best.items()]
    ranked.sort(key=lambda r: -r['score'])
    return ranked[:topn]
