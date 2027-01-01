# -*- coding: utf-8 -*-
"""Map expert feature types and roles to geometry. Keep interval limits, absence tests and flat
regions distinct from discrete absorptions. Report reasons for unstable measurements."""
from __future__ import annotations

import math
import numpy as np

from .explain import endpoint_windows, compute_shoulders


def _finite_xy(wl, refl):
    x = np.asarray(wl, float)
    y = np.asarray(refl, float)
    m = np.isfinite(x) & np.isfinite(y) & (y > 0)
    return x[m], y[m]


def _nearest(x, value):
    return int(np.argmin(np.abs(x - value)))


def _slope(x, y):
    if len(x) < 2 or np.ptp(x) <= 0:
        return float('nan')
    return float(np.polyfit(x, y, 1)[0])


def _monotonic_fraction(y, sign):
    if len(y) < 3 or sign == 0:
        return float('nan')
    d = np.diff(y)
    return float(np.mean(sign * d >= 0))


def _result(entry, status, vector=None, reason='', source=None):
    vector = vector or {}
    scores = modifier_scores(vector, entry.get('modifiers', []))
    return {
        'entry': entry.get('entry'), 'group': entry.get('group'), 'groups': entry.get('groups', []),
        'wavelength': entry.get('wavelength'), 'feature_type': entry.get('feature_type'),
        'spectral_domain': entry.get('spectral_domain'),
        'value_kind': entry.get('value_kind'), 'role': entry.get('role'),
        'polarity': entry.get('polarity'), 'modifiers': entry.get('modifiers', []),
        'interval': entry.get('interval'),
        'attributions': entry.get('attributions', []),
        'attribution_modes': entry.get('attribution_modes', []),
        'shift_notes': entry.get('shift_notes', []),
        'exclusions': entry.get('exclusions', []),
        'shape_notes': entry.get('shape_notes', []),
        'origin_classes': entry.get('origin_classes', []),
        'sentence_ids': entry.get('sentence_ids', []), 'mention_ids': entry.get('mention_ids', []),
        'status': status, 'reason': reason, 'source': source or {},
        'vector': vector,
        'modifier_scores': scores,
        'semantic': semantic_phrase(entry, vector),
        'computed_semantic': computed_phrase(entry, vector, scores),
    }


def band_geometry(wl, refl, center, win=None):
    """Measure full continuum contacts and endpoint windows, falling back to shoulder geometry."""
    x, y = _finite_xy(wl, refl)
    win = win or (0.15 if center <= 3 else (0.25 if center <= 6.5 else 1.0))
    try:
        r = endpoint_windows(x, y, center, win=win)
        method = 'endpoint_windows'
    except ValueError:
        r0 = compute_shoulders(x, y, center, win=win)
        iL, iR = _nearest(x, r0['left']), _nearest(x, r0['right'])
        r = {
            'full_left': r0['left'], 'full_right': r0['right'],
            'left_window': (r0['left'], r0['left']),
            'right_window': (r0['right'], r0['right']),
            'left_val': float(y[iL]), 'right_val': float(y[iR]),
            'band_pos': r0['center'], 'band_min': float(y[_nearest(x, r0['center'])]),
            'depth': r0['depth'],
        }
        method = 'compute_shoulders_fallback'
    lo, hi = r['full_left'], r['full_right']
    width = hi - lo
    if not np.isfinite(r['depth']) or width <= 1e-9:
        raise ValueError('degenerate band geometry')
    if not (lo <= r['band_pos'] <= hi):
        raise ValueError(
            f'band boundaries do not bracket band_pos ({lo:.4f}–{hi:.4f} vs {r["band_pos"]:.4f})')
    iB = _nearest(x, r['band_pos'])
    iC = _nearest(x, center)
    # Store the CR minimum separately because a sloping continuum can shift it relative to the raw minimum.
    from .detect import _cr
    giL, giR = _nearest(x, lo), _nearest(x, hi)
    cr = _cr(y[giL:giR + 1])
    i_cr = int(np.argmin(cr)) + giL
    lv, rv = r['left_val'], r['right_val']
    return {
        'method': method, 'center': center, 'band_pos': r['band_pos'],
        'center_offset': r['band_pos'] - center,
        'cr_band_pos': float(x[i_cr]),
        'center_offset_cr': float(x[i_cr] - center),
        'cr_depth': float(1.0 - cr.min()),
        'observed_reflectance': float(y[iC]),
        'band_min': r['band_min'], 'depth': r['depth'],
        'full_left': lo, 'full_right': hi, 'width': width,
        'left_window': list(r['left_window']), 'right_window': list(r['right_window']),
        'left_val': lv, 'right_val': rv, 'endpoint_mean': float(np.mean([lv, rv])),
        'ratio': float(rv / lv) if lv > 0 else float('nan'),
        'slope': float((rv - lv) / max(width, 1e-9)),
        'abs_slope': float(abs(rv - lv) / max(width, 1e-9)),
        'left_half_width': max(0.0, r['band_pos'] - lo),
        'right_half_width': max(0.0, hi - r['band_pos']),
        'half_width_ratio': float((r['band_pos'] - lo) / max(hi - r['band_pos'], 1e-9)),
    }


def edge_geometry(wl, refl, center, win=None):
    """Measure amplitude, direction, 10–90% width and maximum local slope."""
    x, y = _finite_xy(wl, refl)
    win = win or max(0.16, center * 0.18)
    m = (x >= center - win) & (x <= center + win)
    if m.sum() < 8:
        raise ValueError('edge window too sparse')
    xx, yy = x[m], y[m]
    ic = _nearest(xx, center)
    lo, hi = float(yy.min()), float(yy.max())
    if hi - lo <= 1e-9:
        raise ValueError('edge amplitude too small')
    # Infer direction from the extrema, preferably on opposite sides of the centre.
    left_med = float(np.median(yy[:max(ic, 1)]))
    right_med = float(np.median(yy[min(ic + 1, len(yy) - 1):]))
    delta = right_med - left_med
    direction = 'falling' if delta < 0 else 'rising'
    lo10, hi90 = lo + 0.1 * (hi - lo), lo + 0.9 * (hi - lo)
    slopes = np.diff(yy) / np.diff(xx)
    islope = int(np.argmin(slopes) if direction == 'falling' else np.argmax(slopes))
    # Measure the 10–90% width on the transition containing the steepest slope.
    if direction == 'falling':
        left_candidates = np.where(yy[:islope + 1] >= hi90)[0]
        right_candidates = np.where(yy[islope + 1:] <= lo10)[0]
        s = int(left_candidates[-1]) if len(left_candidates) else 0
        t = int(islope + 1 + right_candidates[0]) if len(right_candidates) else len(yy) - 1
    else:
        left_candidates = np.where(yy[:islope + 1] <= lo10)[0]
        right_candidates = np.where(yy[islope + 1:] >= hi90)[0]
        s = int(left_candidates[-1]) if len(left_candidates) else 0
        t = int(islope + 1 + right_candidates[0]) if len(right_candidates) else len(yy) - 1
    return {
        'method': 'edge_transition', 'center': center,
        'observed_reflectance': float(yy[ic]), 'left_median': left_med,
        'right_median': right_med, 'delta': float(delta),
        'amplitude': float(abs(delta)), 'direction': direction,
        'edge_start': float(xx[s]), 'edge_end': float(xx[t]),
        'edge_width': float(abs(xx[t] - xx[s])),
        'max_slope': float(slopes[islope]),
        'max_slope_wavelength': float((xx[islope] + xx[islope + 1]) / 2),
        'edge_span_reflectance': float(hi - lo),
    }


def trend_geometry(wl, refl, start, direction, interval=None, win=None):
    """Characterize a rising, falling, flat, saturated or transmitting segment."""
    x, y = _finite_xy(wl, refl)
    if interval:
        a, b = interval
        m = (x >= min(a, b)) & (x <= max(a, b))
    else:
        win = win or (1.5 if start <= 3 else 3.0)
        m = (x >= start) & (x <= min(x[-1], start + win))
    if m.sum() < 5:
        raise ValueError('trend window too sparse')
    xx, yy = x[m], y[m]
    sign = -1 if direction in ('downturn', 'falling') else 1
    extreme_i = int(np.argmin(yy) if sign < 0 else np.argmax(yy))
    linear_slope = _slope(xx, yy)
    return {
        'method': 'trend', 'start': float(xx[0]), 'end': float(xx[-1]),
        'length': float(xx[-1] - xx[0]), 'start_val': float(yy[0]),
        'end_val': float(yy[-1]), 'delta': float(yy[-1] - yy[0]),
        'amplitude': float(abs(yy[-1] - yy[0])),
        'extreme_wavelength': float(xx[extreme_i]),
        'extreme_val': float(yy[extreme_i]),
        'linear_slope': linear_slope,
        'mean_val': float(np.mean(yy)),
        'signed_slope': float(sign * linear_slope),
        'monotonic_fraction': _monotonic_fraction(yy, sign),
        'std': float(np.std(yy)), 'cv': float(np.std(yy) / np.mean(yy)) if np.mean(yy) > 0 else float('nan'),
        'direction': direction,
    }


def peak_geometry(wl, refl, center, win=None):
    """Measure a local maximum, prominence, width at half height and symmetry."""
    x, y = _finite_xy(wl, refl)
    win = win or max(0.06, center * 0.05)
    m = (x >= center - win) & (x <= center + win)
    if m.sum() < 7:
        raise ValueError('peak window too sparse')
    xx, yy = x[m], y[m]
    ip = int(np.argmax(yy))
    base = float(min(yy[0], yy[-1]))
    prominence = float(yy[ip] - base)
    if prominence <= 1e-9:
        raise ValueError('peak prominence too small')
    half = base + prominence / 2
    above = np.where(yy >= half)[0]
    left, right = float(xx[above[0]]), float(xx[above[-1]])
    return {
        'method': 'peak', 'center': center, 'peak_pos': float(xx[ip]),
        'center_offset': float(xx[ip] - center), 'peak_val': float(yy[ip]),
        'base_val': base, 'prominence': prominence,
        'relative_prominence': float(prominence / yy[ip]) if yy[ip] > 0 else float('nan'),
        'half_left': left, 'half_right': right, 'width': right - left,
        'left_half_width': float(xx[ip] - left),
        'right_half_width': float(right - xx[ip]),
        'half_width_ratio': float((xx[ip] - left) / max(right - xx[ip], 1e-9)),
    }


def absence_geometry(wl, refl, center, interval=None):
    """Test whether the maximum depression stays below the absence threshold."""
    x, y = _finite_xy(wl, refl)
    if interval:
        m = (x >= min(interval)) & (x <= max(interval))
    else:
        m = (x >= center - 0.08) & (x <= center + 0.08)
    if m.sum() < 8:
        raise ValueError('absence window too sparse')
    from .detect import _cr, detect_bands
    xx, yy = x[m], y[m]
    cr = _cr(yy)
    max_depth = float(1.0 - cr.min())
    bands = detect_bands(xx, yy, window=min(0.15, max(0.03, (xx[-1] - xx[0]) / 2)),
                         depth_min=0.02, wl_min=xx[0], wl_max=xx[-1])
    return {
        'method': 'absence', 'center': center,
        'region': [float(xx[0]), float(xx[-1])],
        'max_cr_depth': max_depth,
        'mean_cr': float(np.mean(cr)), 'detected_band_count': len(bands),
        'absence_confirmed': bool(max_depth < 0.03 and not bands),
    }


def ratio_geometry(wl, refl, pair, win=0.06):
    """Measure both narrow-window depths and their ratio."""
    x, y = _finite_xy(wl, refl)
    depths = []
    for c in pair:
        try:
            r0 = compute_shoulders(x, y, c, win=win)
            depths.append(float(r0['depth']))
        except ValueError:
            depths.append(None)
    if any(d is None for d in depths):
        raise ValueError('ratio band geometry unresolved')
    return {
        'method': 'band_depth_ratio', 'pair': [float(pair[0]), float(pair[1])],
        'depth_a': depths[0], 'depth_b': depths[1],
        'ratio_measured': float(depths[1] / depths[0]) if depths[0] > 0 else float('nan'),
    }


def characterize_feature(wl, refl, entry, source=None):
    """Convert a corpus feature into a typed measurement vector."""
    typ = entry.get('feature_type', 'band')
    center = float(entry['wavelength'])
    interval = entry.get('interval')
    source = source or {}
    try:
        if entry.get('polarity') == 'absent':
            vec = absence_geometry(wl, refl, center, interval)
            return _result(entry, 'ok', vec, source=source)
        if entry.get('value_kind') == 'range_interval':
            if not interval:
                return _result(entry, 'skipped', reason='range endpoint without interval', source=source)
            direction = ('downturn' if interval[0] > interval[1] else 'upturn')
            vec = trend_geometry(wl, refl, interval[0], direction, interval)
            if typ == 'flat_region':
                vec['relative_slope'] = float(abs(vec['linear_slope']) / max(vec['mean_val'], 1e-9))
                vec['flatness'] = float(1.0 / (1.0 + 100.0 * vec['cv'] + 2.0 * vec['relative_slope']))
            return _result(entry, 'ok', vec, source=source)
        if typ == 'band':
            if entry.get('spectral_domain') == 'far_ir' or center > 6.5:
                vec = peak_geometry(wl, refl, center, win=max(1.0, center * 0.04))
                vec['method'] = 'far_ir_peak'
                vec['geometry_note'] = 'far-IR band compiled as reflectance peak, not VNIR absorption shoulders'
            else:
                vec = band_geometry(wl, refl, center)
        elif typ == 'edge':
            vec = edge_geometry(wl, refl, center)
        elif typ in ('downturn', 'upturn', 'flat_region', 'saturation', 'transmission_edge', 'feature_region'):
            direction = 'downturn' if typ == 'downturn' else 'upturn'
            vec = trend_geometry(wl, refl, center, direction, interval)
            if typ == 'flat_region':
                vec['relative_slope'] = float(abs(vec['linear_slope']) / max(vec['mean_val'], 1e-9))
                vec['flatness'] = float(1.0 / (1.0 + 100.0 * vec['cv'] + 2.0 * vec['relative_slope']))
            if typ == 'saturation':
                vec['saturation_score'] = float(1.0 / (1.0 + 100.0 * abs(vec['linear_slope']) + vec['cv']))
        elif typ == 'peak':
            vec = peak_geometry(wl, refl, center)
        elif typ == 'ratio':
            vec = ratio_geometry(wl, refl, interval)
        elif typ == 'inflection':
            vec = edge_geometry(wl, refl, center, win=max(0.08, center * 0.08))
        elif typ == 'reflectance_feature':
            vec = trend_geometry(wl, refl, center, 'upturn', interval, win=0.12)
        else:
            return _result(entry, 'unsupported', reason=f'unsupported feature_type {typ}', source=source)
        return _result(entry, 'ok', vec, source=source)
    except ValueError as exc:
        return _result(entry, 'geometry_unresolved', reason=str(exc), source=source)


def _combine(*parts):
    """Count missing components as zero with a fixed denominator to reflect incomplete
    evidence."""
    vals = [p for p in parts if p is not None]
    if not vals:
        return None
    return sum(vals) / len(parts)


def modifier_scores(vector, modifiers):
    """Compare each expert modifier with its geometric threshold."""
    out = {}
    if not vector:
        return out
    width = vector.get('width') or vector.get('edge_width') or vector.get('length')
    depth = vector.get('depth') or vector.get('prominence') or vector.get('amplitude')
    ratio = vector.get('ratio') or vector.get('half_width_ratio')
    slope = vector.get('abs_slope') or vector.get('signed_slope') or abs(vector.get('linear_slope', float('nan')))
    for mod in modifiers:
        if mod == 'broad':
            score = _score_ge(width, 0.20, 0.25)
            evidence = {'width': width, 'rule': 'width≥0.20 (median broad≈0.25)'}
        elif mod == 'narrow':
            score = _combine(_score_le(width, 0.17, 0.14), _score_ge(depth, 0.30, 0.50))
            evidence = {'width': width, 'depth': depth, 'rule': 'width≤0.17 + depth≥0.30'}
        elif mod in ('strong', 'intense'):
            score = _score_ge(depth, 0.20 if mod == 'strong' else 0.25,
                              0.48 if mod == 'strong' else 0.50)
            evidence = {'depth': depth, 'rule': 'depth≥0.20/0.25'}
        elif mod == 'weak':
            score = _score_le(depth, 0.08, 0.035)
            evidence = {'depth': depth, 'rule': 'depth≤0.08 (median weak≈0.035)'}
        elif mod in ('sharp', 'narrow'):
            score = _combine(_score_le(width, 0.16, 0.12), _score_le(depth, 0.05, 0.02))
            evidence = {'width': width, 'depth': depth, 'rule': 'width≤0.16 + depth≤0.05'}
        elif mod == 'symmetrical':
            score = _score_near(ratio, 1.0, 0.15)
            evidence = {'ratio': ratio, 'rule': '|ratio−1|≤0.15'}
        elif mod in ('complex', 'composite', 'doublet', 'triplet'):
            score = None
            evidence = {'rule': '需多带联合判定，当前仅保留标签'}
        else:
            score = None
            evidence = {'rule': '未建模修饰词'}
        out[mod] = {'score': score, 'evidence': evidence}
    return out


def _score_ge(x, threshold, full):
    if x is None or not np.isfinite(x):
        return None
    return float(np.clip((x - threshold) / max(full - threshold, 1e-9) * 0.5 + 0.5, 0.0, 1.0))


def _score_le(x, threshold, full):
    if x is None or not np.isfinite(x):
        return None
    return float(np.clip((threshold - x) / max(threshold - full, 1e-9) * 0.5 + 0.5, 0.0, 1.0))


def _score_near(x, target, tol):
    if x is None or not np.isfinite(x):
        return None
    return float(np.clip(1.0 - abs(x - target) / tol, 0.0, 1.0))


def semantic_phrase(entry, vector):
    """Combine an entry and its measurements into a descriptive phrase."""
    typ = entry.get('feature_type', 'band')
    wl = entry.get('wavelength')
    mods = entry.get('modifiers', [])
    mod_txt = (' ' + ' '.join(mods)) if mods else ''
    if entry.get('polarity') == 'absent':
        if vector.get('absence_confirmed'):
            return f'no detectable absorption near {wl:.4g} microns (max CR depth {vector.get("max_cr_depth", 0):.3f})'
        return f'absence statement near {wl:.4g} microns; confirmation unresolved'
    if entry.get('value_kind') == 'range_interval' and vector:
        return (f'a{mod_txt} {typ} interval {vector.get("start", wl):.4g}–{vector.get("end", wl):.4g} microns '
                f'(slope={vector.get("linear_slope", float("nan")):.3f}, cv={vector.get("cv", float("nan")):.3f})')
    if typ == 'band' and vector:
        if vector.get('method') == 'far_ir_peak':
            return (f'a{mod_txt} far-IR band near {wl:.4g} microns '
                    f'(reflectance peak prominence={vector.get("prominence", float("nan")):.3f})')
        article = 'an' if not mods else 'a'
        return (f'{article}{mod_txt} absorption centered at {wl:.4g} microns '
                f'(depth={vector.get("depth", float("nan")):.3f}, width={vector.get("width", float("nan")):.3f} µm)')
    if typ == 'edge' and vector:
        return (f'a{mod_txt} {vector.get("direction", "")} absorption edge centered at {wl:.4g} microns '
                f'(Δ={vector.get("delta", float("nan")):.3f})')
    if typ in ('downturn', 'upturn') and vector:
        return (f'a spectral {typ} from {vector.get("start", wl):.4g} to {vector.get("end", wl):.4g} microns '
                f'(slope={vector.get("linear_slope", float("nan")):.3f})')
    if typ == 'ratio' and vector:
        p = vector.get('pair', [wl, wl])
        attrs = entry.get('attributions') or []
        modes = entry.get('attribution_modes') or []
        tail = ''
        if attrs:
            joiner = '|' if 'or' in modes else ', '
            tail = f' indicating {joiner.join(attrs)}'
        return (f'a band depth ratio of {p[0]:.3g}/{p[1]:.3g} micron bands '
                f'(measured r={vector.get("ratio_measured", float("nan")):.3f}){tail}')
    if typ == 'peak' and vector:
        return f'a{mod_txt} reflectance peak near {wl:.4g} microns (prominence={vector.get("prominence", float("nan")):.3f})'
    return f'{typ} feature near {wl:.4g} microns'


def computed_phrase(entry, vector, scores):
    """Keep descriptors with geometric support of at least 0.5."""
    mods = [m for m, s in scores.items()
            if s.get('score') is not None and s['score'] >= 0.5]
    e = dict(entry)
    e['modifiers'] = mods
    return semantic_phrase(e, vector)
