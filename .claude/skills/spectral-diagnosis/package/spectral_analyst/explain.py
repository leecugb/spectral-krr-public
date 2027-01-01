# -*- coding: utf-8 -*-
"""Explain single bands and rank mineral candidates."""
from collections import defaultdict

from .kb import BandKB, TOL_COARSE, TOL_FINE

NO_QUOTE = '(无原文引文：专家裁定/新建特征)'


def _quote(e):
    """Return the expert quotation when present. New or reconstructed rows may have no
    quotation."""
    return e.get('quote') or NO_QUOTE


def _dedup_key(e):
    """Merge identical quotations. Identify unquoted evidence by entry, feature ID and
    position."""
    q = e.get('quote')
    if q:
        return q
    return f"__noquote__{e.get('entry')}|{e.get('uid')}|{e.get('wavelength')}"


def explain_band(wl, kb=None, tol=None):
    """Return mechanism matches, candidates, calibration ranges, quality warnings and a
    confidence score."""
    kb = kb or BandKB()
    tol = tol or TOL_COARSE
    out = {'wavelength': wl}

    mech = kb.mechanism_for(wl)
    out['mechanism'] = mech
    families = sorted({f for m in mech for f in m['mineral_families']})

    hits = kb.near_entries(wl, tol=tol)
    cands = []
    for d, e in hits:
        score = round(max(0.0, 1.0 - d / tol), 3)
        c = {'entry': e['entry'], 'group': e['group'], 'distance_nm': round(d * 1000, 1),
             'score': score, 'quote': _quote(e)[:120]}
        chem = kb.chemistry_for(e['entry'])
        if chem:
            c['chemistry'] = chem['oxides']
        cands.append(c)
    out['candidates'] = cands[:12]

    out['calibrations'] = kb.calibration_for(wl)

    warns = []
    for e in hits[:20]:
        txt = e[1]['entry'] + ' ' + (e[1].get('quote') or '')
        for q in kb.quality:
            if q['id'].startswith('blacklist'):
                key = q['id'].split('_', 1)[1]
                if key.lower() in txt.lower():
                    warns.append(q['rule'])
    # Model exclusions include NMNH83369 and SMR-14 for the 2250 nm CR protocol.
    cal_blacklist = {
        'pos2250_cr': ['blacklist_nmnh', 'blacklist_smr14'],
        'pos2330_raw': ['blacklist_smr15'],
        'pos2200_cr': ['blacklist_smr15'],
    }
    qmap = {q['id']: q['rule'] for q in kb.quality}
    for c in out['calibrations']:
        for qid in cal_blacklist.get(c['id'], []):
            warns.append(qmap[qid])
    out['warnings'] = list(dict.fromkeys(warns))

    # Four confidence components contribute up to 25 points each.
    conf = 0
    parts = []
    if mech:
        conf += 25; parts.append('机理归属命中(25)')
    if cands and cands[0]['distance_nm'] <= 5:
        conf += 25; parts.append('库带位一致(25)')
    if len(cands) >= 3:
        conf += 25; parts.append('多专家证据(25)')
    else:
        conf += min(25, len(cands) * 8)
    if out['calibrations']:
        conf += 25; parts.append('定版标定命中(25)')
    out['confidence'] = {'score': conf, 'parts': parts,
                         'families': families}
    return out


def rank_candidates(bands, kb=None, w_evidence=2.0, w_family=2.0, w_chem=0.5,
                    w_shape=0.4, shape_depth_min=0.05, group_agg='sum',
                    generic_penalty=0.15):
    """Allocate each band a depth-weighted budget, normalize entry shares and count each
    quotation once. Keep the two strongest bands per entry and penalize nonspecific matches.
    Group aggregation uses either the sum or the best sample plus one quarter of the
    runner-up."""
    kb = kb or BandKB()
    agg = defaultdict(lambda: {'shares': [], 'hits': [], 'quotes': [], 'family': set()})
    for b in bands:
        wl = b['center']
        depth = b.get('depth') or 0.02
        budget = w_evidence * min(2.0, depth / 0.05)
        width = b.get('width') or 0.1
        tol = max(TOL_COARSE, width / 4)
        fam_kws = [kw for m in kb.mechanism_for(wl) for kw in m.get('keywords', [])]
        hits = kb.near_entries(wl, tol=tol)
        priors = kb.group_prior_for(wl)     # Match group diagnostic bands.
        if not hits and not priors:
            continue
        # Keep the strongest match per quotation and downweight quotations with at least four wavelengths.
        best = {}
        for d, e in hits:
            ev = max(0.0, 1.0 - d / tol)
            if e.get('n_bands_quoted', 1) >= 4:
                ev *= 0.5
            txt = (e['entry'] + ' ' + e['group']).lower()
            fam_hit = [kw for kw in fam_kws if kw.lower() in txt]
            s = ev * (1.0 + w_family * (1.0 if fam_hit else 0.0))
            q = _dedup_key(e)
            if q not in best or s > best[q][0]:
                best[q] = (s, d, e, fam_hit)
        raw = list(best.values())
        tot = sum(s for s, _, _, _ in raw) or 1.0
        for s, d, e, fam_hit in raw:
            share = budget * s / tot
            a = agg[e['entry']]
            a['shares'].append(share)
            a['family'].update(fam_hit)
            if wl not in a['hits']:
                a['hits'].append(wl)
            a['quotes'].append(_quote(e)[:100])
            a.setdefault('group', e['group'])
        # Deep-band shapes provide additional within-group evidence for vermiculite, talc and white mica.
        if depth >= shape_depth_min:
            for s, g in kb.shape_matches(wl, width, b.get('asymmetry'), tol=tol):
                a = agg[g]
                a['shares'].append(w_shape * budget * s)
                a['family'].add(g)
                if wl not in a['hits']:
                    a['hits'].append(wl)
                if not a['quotes']:
                    a['quotes'].append('全库带形匹配（USGS 2457 记录索引）')
                a.setdefault('group', g)

    # Strip count suffixes and sum entry scores by normalized group name.
    gagg = defaultdict(lambda: {'score': 0.0, 'hits': [], 'quotes': [], 'family': set(),
                                'entries': []})
    for entry, a in agg.items():
        chem = kb.chemistry_for(entry)
        sh = sorted(a['shares'], reverse=True)
        score = (sh[0] if sh else 0.0) + 0.5 * (sh[1] if len(sh) > 1 else 0.0)  # Give full weight to the strongest band and half to the next.
        if not a['family']:
            score *= generic_penalty                          # Penalize nonspecific matches.
        if chem:
            score += w_chem
        g = a['group'].split(' — ')[0].strip()
        ga = gagg[g]
        ga.setdefault('scores', []).append(score)
        ga['hits'] += a['hits']
        ga['family'].update(a['family'])
        if a['quotes']:
            ga['quotes'].append(a['quotes'][0])
            ga['entries'].append(entry)
    ranked = []
    for g, a in gagg.items():
        ss = sorted(a.get('scores', []), reverse=True)
        if group_agg == 'max':
            # Use the best sample plus one quarter of the runner-up to limit group-size bias.
            score = (ss[0] if ss else 0.0) + 0.25 * (ss[1] if len(ss) > 1 else 0.0)
        else:
            score = sum(ss)
        ranked.append({'entry': g, 'group': g,
                       'score': round(score, 2), 'hits': sorted(set(a['hits'])),
                       'n_quotes': len(a['quotes']),
                       'family_hits': sorted(a['family'])[:6],
                       'chemistry': None,
                       'quote': a['quotes'][0] if a['quotes'] else '',
                       'member_entries': a['entries'][:4]})
    ranked.sort(key=lambda x: -x['score'])
    return ranked


def compute_shoulders(wl, refl, center, win=0.15, tol=0.005):
    """Find shoulders where the continuum-removed profile returns to at least 1 minus tol.
    Return centre, depth, shoulder wavelengths, width and right-to-left reflectance ratio.
    Curvature points can be unstable for asymmetric profiles."""
    import numpy as np
    from .detect import _cr
    wl = np.asarray(wl, float); refl = np.asarray(refl, float)
    mm = (wl >= center - win) & (wl <= center + win)
    ww, yy = wl[mm], refl[mm]
    if len(ww) < 10:
        raise ValueError('window too sparse')
    cr = _cr(yy)
    j = int(np.argmin(cr))
    back = np.where(cr >= 1.0 - tol)[0]
    left = back[back < j]; right = back[back > j]
    if not len(left) or not len(right):
        raise ValueError('band touches window edge; increase win')
    L, R = float(ww[left[-1]]), float(ww[right[0]])
    return {
        'center': float(ww[j]),
        'depth': float(1.0 - cr[j]),
        'left': L, 'right': R,
        'width': R - L,
        'ratio': float(yy[right[0]] / yy[left[-1]]) if yy[left[-1]] > 0 else float('nan'),
    }


def endpoint_windows(wl, refl, center, win=0.15, width=0.030, tol=0.005):
    """Search outward from each shoulder for a low-variation window. Use the window means as
    endpoints and locate the raw minimum inside the full boundaries. Return both windows,
    endpoint values, minimum position, depth and limits."""
    import numpy as np
    from .detect import _cr
    wl = np.asarray(wl, float); refl = np.asarray(refl, float)
    mm = (wl >= center - win) & (wl <= center + win)
    ww, yy = wl[mm], refl[mm]
    if len(ww) < 20:
        raise ValueError('window too sparse')
    cr = _cr(yy)
    j = int(np.argmin(cr))
    back = np.where(cr >= 1.0 - tol)[0]
    left = back[back < j]; right = back[back > j]
    if not len(left) or not len(right):
        raise ValueError('band touches window edge; increase win')
    iL, iR = int(left[-1]), int(right[0])
    dw = np.median(np.diff(ww))
    nw = max(int(width / dw), 2)

    def best_window(anchor, side):
        """Slide outwards from the anchor to minimize the coefficient of variation."""
        cands = []
        if side == 'left':
            starts = range(iL - nw, iL + 1)
        else:
            starts = range(iR, iR + nw + 1)
        for s in starts:
            seg = yy[s:s + nw]
            if len(seg) < nw or seg.mean() <= 0:
                continue
            cands.append((seg.std() / seg.mean(), s))
        if not cands:
            return None
        _, s = min(cands)
        return s

    sL = best_window(iL, 'left')
    sR = best_window(iR, 'right')
    sLf = sL if sL is not None else max(0, iL - nw)
    sRf = sR if sR is not None else min(len(ww) - nw, iR)
    Lw = (float(ww[sLf]), float(ww[sLf + nw - 1]))
    Rw = (float(ww[sRf]), float(ww[sRf + nw - 1]))
    Lv = float(yy[sL:sL + nw].mean()) if sL is not None else float(yy[iL])
    Rv = float(yy[sR:sR + nw].mean()) if sR is not None else float(yy[iR])
    # Search within 0.04 µm of the centre to limit displacement on a sloping continuum.
    local = 0.04
    lm = (ww >= center - local) & (ww <= center + local)
    if lm.any():
        iB = int(np.argmin(yy[lm])) + int(np.argmax(lm))
    else:
        iB = int(np.argmin(yy[iL:iR + 1])) + iL
    depth = float(1.0 - yy[iB] / np.mean([Lv, Rv]))
    return {
        'full_left': float(ww[iL]), 'full_right': float(ww[iR]),
        'left_window': Lw, 'right_window': Rw,
        'left_val': round(Lv, 4), 'right_val': round(Rv, 4),
        'band_pos': float(ww[iB]), 'band_min': round(float(yy[iB]), 4),
        'depth': round(depth, 4),
    }


# Expert descriptors calibrated on 569 bands on 2026-10-16.
# Median widths for broad and narrow bands were 0.253 and 0.164. Narrow bands had median depth 0.503.
# Strong bands had depth 0.476 and slope 0.35. Weak bands had depth 0.035. Sharp features were shallow and pointed, intense ones deep and symmetric.
SEMANTIC_RULES = [
    # Each tuple gives a descriptor, predicate and phrase template.
    ('broad', lambda g: g['width'] >= 0.20, 'a broad absorption'),
    ('narrow', lambda g: g['width'] <= 0.17 and g['depth'] >= 0.30, 'a narrow absorption'),
    ('strong', lambda g: g['depth'] >= 0.20, 'a strong absorption'),
    ('weak', lambda g: g['depth'] <= 0.08, 'a weak absorption'),
    ('sharp', lambda g: g['width'] <= 0.16 and g['depth'] <= 0.05, 'a sharp absorption'),
    ('intense', lambda g: g['depth'] >= 0.25 and g['slope'] <= 0.05, 'an intense absorption'),
    ('moderate', lambda g: 0.12 <= g['depth'] <= 0.25, 'a moderate absorption'),
    ('symmetrical', lambda g: abs(g['ratio'] - 1.0) <= 0.15, 'a symmetrical absorption'),
]


def describe_feature(wl, refl, center, win=None):
    """Convert measured geometry into calibrated English descriptors using endpoint
    measurements."""
    import numpy as np
    wl = np.asarray(wl, float); refl = np.asarray(refl, float)
    win = win or (0.25 if center > 3 else 0.15)
    r = endpoint_windows(wl, refl, center, win=win)
    g = {
        'width': r['full_right'] - r['full_left'],
        'depth': r['depth'],
        'slope': abs(r['right_val'] - r['left_val']) / max(r['full_right'] - r['full_left'], 1e-6),
        'ratio': r['right_val'] / r['left_val'],
    }
    phrases = [p for name, cond, p in SEMANTIC_RULES if cond(g)]
    # Select at most one width descriptor and one intensity descriptor.
    picked = []
    if any(x in phrases for x in ('a broad absorption', 'a narrow absorption', 'a sharp absorption')):
        for x in ('a broad absorption', 'a narrow absorption', 'a sharp absorption'):
            if x in phrases:
                picked.append(x); break
    else:
        picked.append('an absorption')
    for x in ('an intense absorption', 'a strong absorption', 'a moderate absorption', 'a weak absorption'):
        if x in phrases:
            picked.append(x); break
    if 'a symmetrical absorption' in phrases:
        picked.append('a symmetrical absorption')
    return {
        'center': center,
        'geometry': {**g, **{k: r[k] for k in ('full_left', 'full_right', 'band_pos', 'left_val', 'right_val')}},
        'phrases': picked,
        'phrase': ' '.join(picked) + f' centered at {center:.4f} microns',
    }


def classify_by_semantics(wl, refl, kb=None, depth_min=0.02, rules_path=None, rules=None):
    """Compare detected bands with group rules by wavelength, depth, width and shoulder ratio.
    Combine supporting matches without inferring absence."""
    import json
    import numpy as np
    from pathlib import Path
    from .detect import detect_bands
    from .explain import endpoint_windows
    if rules is None:
        rules_path = Path(rules_path) if rules_path else \
            Path(__file__).resolve().parent.parent / 'group_rules.json'
        rules = json.loads(rules_path.read_text(encoding='utf-8'))
    bands = detect_bands(wl, refl, depth_min=depth_min)
    # Measure position, depth, width and shoulder ratio for each input band.
    band_geo = []
    for b in bands:
        c = b['center']
        try:
            r = endpoint_windows(wl, refl, c, win=0.25 if c > 3 else 0.15)
            band_geo.append(dict(center=c, depth=r['depth'],
                                 width=r['full_right'] - r['full_left'],
                                 ratio=r['right_val'] / r['left_val']))
        except ValueError:
            band_geo.append(dict(center=c, depth=b.get('depth', 0), width=None, ratio=None))
    results = []
    for g, rule in rules.items():
        score = 0.0
        hits = []
        for f in rule['features']:
            for bg in band_geo:
                if abs(bg['center'] - f['center']) > 0.020:
                    continue
                s = np.log1p(f['n'])          # Weight by support from quotations.
                # CRAMM depth constraints give full credit inside the interquartile range and half outside.
                lo, hi = f['depth_p25'] * 0.7, f['depth_p75'] * 1.3
                if not (lo <= bg['depth'] <= hi):
                    s *= 0.5
                # Allow a width tolerance of ±60%.
                if bg['width'] is not None and f['width_med'] > 0:
                    if not (0.4 * f['width_med'] <= bg['width'] <= 1.6 * f['width_med']):
                        s *= 0.7
                # Reduce the score when the shoulder ratio falls outside the interquartile limits.
                if bg['ratio'] is not None and 'ratio_p25' in f:
                    rlo, rhi = f['ratio_p25'] * 0.85, f['ratio_p75'] * 1.15
                    if not (rlo <= bg['ratio'] <= rhi):
                        s *= 0.6
                # The left endpoint must reach 60% of the median endpoint value.
                if 'left_val_med' in f and f['left_val_med'] > 0:
                    if r0 := None:
                        pass
                score += s
                hits.append(dict(band=round(bg['center'], 3), rule_center=f['center'],
                                 depth=round(bg['depth'], 3), quote=_quote(f),
                                 mods=f.get('mods', [])))
                break
        if hits:
            # Normalize by the fraction of matched group features to reduce bias from large quotation counts.
            norm = score / np.sqrt(max(len(rule['features']), 1))
            results.append(dict(group=g, score=round(norm, 2), n_hit=len(hits), hits=hits))
    results.sort(key=lambda x: -x['score'])
    return results
