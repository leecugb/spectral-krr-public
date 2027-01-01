# -*- coding: utf-8 -*-
"""Compare water, hydroxyl and mica indicators with the stored mechanism audit. Return hints
for review separately from measured observations."""
from __future__ import annotations

# Use the same depth classes as mechanism_audit.py.
NOISE = 0.003
WEAK = 0.02


def _cr_min_depth(x, y, lo, hi):
    """Measure the minimum against the endpoint chord over [lo, hi]. Reject a minimum at either
    endpoint."""
    idx = [i for i in range(len(x)) if lo <= x[i] <= hi]
    if len(idx) < 3:
        return None
    i0, i1 = idx[0], idx[-1]
    if x[i1] == x[i0]:
        return None
    best = None
    for i in idx:
        c = y[i0] + (y[i1] - y[i0]) * (x[i] - x[i0]) / (x[i1] - x[i0])
        if abs(c) < 1e-12:
            continue
        depth = 1 - y[i] / c
        if best is None or depth > best:
            best = depth
    if best is None:
        return None
    if best <= 0:
        return best          # Keep negative depths where CR exceeds one.
    # Exclude endpoint minima as in the audit.
    imin = min(idx, key=lambda i: y[i] / (y[i0] + (y[i1] - y[i0]) * (x[i] - x[i0]) / (x[i1] - x[i0]) or 1e-12))
    if imin in (i0, i1):
        return None
    return best


def water_hydroxyl_insight(x, y):
    """Compare 1.4 and 1.9 µm depths to assess hydroxyl and water indicators."""
    d14 = _cr_min_depth(x, y, 1.35, 1.45)
    d19 = _cr_min_depth(x, y, 1.85, 1.95)
    if d14 is None and d19 is None:
        conclusion = 'no_coverage'
    elif (d19 or 0) >= WEAK:
        conclusion = 'water_present'              # A 1.9 µm absorption suggests molecular water.
    elif (d19 or 0) < NOISE and (d14 or 0) >= WEAK:
        conclusion = 'hydroxyl_only'              # An isolated 1.4 µm band suggests OH with little water.
    elif (d14 or 0) >= WEAK or (d19 or 0) >= NOISE:
        conclusion = 'mixed'                      # Strong 1.4 µm and weak but nonzero 1.9 µm absorption suggest dominant OH with minor water.
    else:
        conclusion = 'weak_or_absent'
    return {'depth_1_4': None if d14 is None else round(d14, 4),
            'depth_1_9': None if d19 is None else round(d19, 4),
            'conclusion': conclusion,
            'rule': 'water_vs_hydroxyl_1.4_1.9（mechanism_audit 同口径）',
            'confidence': 'candidate'}


def mica_structure_insight(centers):
    """Use the 2.0–2.5 µm band pattern to propose an octahedral arrangement for mica."""
    positions = sorted(c for c in centers if 2.0 < c < 2.5)
    if not positions:
        return {'inferred_structure': 'no_band_in_2.0_2.5', 'band_positions_2.0_2.5': [],
                'confidence': 'candidate'}
    has_mg = any(2.28 < c < 2.42 for c in positions)
    has_al = any(2.18 < c < 2.24 for c in positions)
    struct = ('trioctahedral_MgOH' if has_mg and not has_al
              else 'dioctahedral_AlOH' if has_al else 'mixed_or_indeterminate')
    return {'inferred_structure': struct, 'band_positions_2.0_2.5': positions,
            'rule': 'AlOH 2.2 vs MgOH 2.32/2.38（mechanism_audit 同口径）',
            'confidence': 'candidate(溯因推断)'}


def unmodeled_hints(centers, audit_records, tol=0.02, depth_min=0.05, topn=5):
    """Find strong absorptions without modelled expert bands in the audit records."""
    hints = []
    for rec in audit_records or []:
        entry = rec.get('entry')
        for c in rec.get('unmodeled_candidates') or []:
            center = c.get('center')
            depth = c.get('depth') or 0.0
            if center is None or depth < depth_min:
                continue
            d = min((abs(center - q) for q in centers), default=1e9)
            if d <= tol:
                hints.append({'entry': entry, 'center': center,
                              'depth': round(depth, 4),
                              'position_delta': round(d, 4),
                              'endpoints': c.get('endpoints'),
                              'mechanism_candidates': c.get('mechanism_candidates') or [],
                              'note': '库内未建模强吸收，仅供专家裁定参考，不自动建带'})
    hints.sort(key=lambda h: -h['depth'])
    return hints[:topn]
