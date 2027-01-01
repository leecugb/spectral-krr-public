#!/usr/bin/env python3
"""Generic spectral feature detector (spectral-features skill), v2.

Usage:
  python3 -I analyze.py --record R.txt --axis A.txt [--out report.json]
  python3 -I analyze.py --xy two_column.txt [--out report.json]

All outputs are candidates with evidence, never final mineral assignments.

v2 rules learned from adjudicated cases (252 Cobalt violet, Microcline HS103,
Plywood GDS365, Goethite MPCMA2-C):
  R1 input QA: first-column parsing, physical-range and length checks, with
     explicit non-finite and negative-reflectance counts, policies and warnings
     (negative reflectance is flagged and never yields CR depth on a non-positive
     continuum; clean(..., allow_negative=False) drops negative points).
  R2 overlap separation: intervals are bracketed by neighboring significant
     maxima BEFORE geometry is computed (never merge by identical CR position).
  R3 shoulder detection: internal CR minima on monotonic wings, gated by a
     3-sigma noise floor; raw_at_endpoint is recorded, not fatal.
  R4 narrowing with position-compatibility check: half-depth narrowing is
     adopted only when the CR band position stays within 0.02 um; otherwise the
     wide window is kept and window_sensitive is flagged (dual-track position).
  R5 edge/noise artifacts are labeled, not promoted to bands.
  R6 every band carries a fingerprint (interval point list) and dual-track
     semantics (raw vs CR position, modifier/attribution candidates).
"""
import argparse, json, math, sys
from pathlib import Path

CENTER_TOLERANCE = 0.02  # um, from adjudicated center-refinement practice


def numeric_values(path, first_column_only=True):
    out = []
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        tokens = line.replace(",", " ").split()
        if first_column_only:
            tokens = tokens[:1]
        for tok in tokens:
            try:
                out.append(float(tok))
            except ValueError:
                pass
    return out


def _contiguous_segments(x, dropped_wavelengths=None, gap_ratio=3.0, absolute_gap_um=0.008):
    """Return valid wavelength segments and explicit internal gaps.

    A dropped finite-wavelength channel always separates its neighbors.  Without
    dropped points, a gap is flagged only when it exceeds both the declared
    absolute working scale and the local sampling-step ratio.  These are QA
    working parameters, not universal instrument constants.
    """
    if not x:
        return [], []
    dropped = sorted(set(dropped_wavelengths or []))
    steps = [b - a for a, b in zip(x, x[1:])]
    breaks = {}
    dropped_index = 0
    for index, (left, right) in enumerate(zip(x, x[1:])):
        while dropped_index < len(dropped) and dropped[dropped_index] <= left:
            dropped_index += 1
        between = []
        cursor = dropped_index
        while cursor < len(dropped) and dropped[cursor] < right:
            between.append(dropped[cursor])
            cursor += 1
        neighbors = steps[max(0, index - 3):index] + steps[index + 1:index + 4]
        reference = sorted(neighbors)[len(neighbors) // 2] if neighbors else 0.0
        sampling_gap = right - left > max(absolute_gap_um, gap_ratio * reference)
        if between or sampling_gap:
            breaks[index] = {
                "left": left, "right": right, "gap_um": right - left,
                "dropped_channel_count": len(between),
                "reason": "dropped_channel_interval" if between else "sampling_gap",
                "local_reference_step_um": reference,
                "gap_ratio_working_parameter": gap_ratio,
                "absolute_gap_working_parameter_um": absolute_gap_um,
            }
    segments = []
    start = 0
    for index in range(len(x)):
        if index in breaks:
            segments.append({"left": x[start], "right": x[index], "point_count": index - start + 1})
            start = index + 1
    segments.append({"left": x[start], "right": x[-1], "point_count": len(x) - start})
    return segments, list(breaks.values())


def contiguous_segment(qa, left, right, tolerance=1e-9):
    """Return one valid segment covering the closed interval, if one exists."""
    for segment in (qa or {}).get("contiguous_segments") or []:
        if segment["left"] - tolerance <= left and right <= segment["right"] + tolerance:
            return dict(segment)
    return None


def clean_with_qa(x, y, allow_negative=True):
    """Clean axis/reflectance pairs and report explicit physical-input QA.

    Non-finite values, wavelengths outside [0.01, 1000.0] um, extreme magnitudes
    (|y| >= 1e30) and near-duplicate wavelengths are removed. Negative
    reflectance is physically invalid for reflectance-ratio (CR) geometry:
    by default (allow_negative=True, legacy-compatible) negative points are
    retained for traceability but explicitly counted and flagged in QA, so
    downstream consumers can see them and non-positive continuum values are
    blocked from CR division. With allow_negative=False negative points are
    dropped explicitly instead of entering geometry.
    """
    if len(x) != len(y):
        raise ValueError(f"axis/record length mismatch: {len(x)} vs {len(y)}")
    nonfinite_x = nonfinite_y = out_of_range_x = 0
    extreme_y = negative_y = 0
    dropped_wavelengths = []
    pairs = []
    for a, b in zip(x, y):
        if not math.isfinite(a):
            nonfinite_x += 1
            continue
        if not math.isfinite(b):
            nonfinite_y += 1
            dropped_wavelengths.append(a)
            continue
        if b < 0:
            negative_y += 1
        if abs(b) >= 1e30:
            extreme_y += 1
            dropped_wavelengths.append(a)
        if not 0.01 <= a <= 1000.0:
            out_of_range_x += 1
            continue
        if not -1e30 < b < 1e30:
            continue
        if b < 0 and not allow_negative:
            dropped_wavelengths.append(a)
            continue
        pairs.append((a, b))
    pairs.sort()
    deduped = []
    for p in pairs:
        if deduped and abs(p[0] - deduped[-1][0]) < 1e-9:
            continue
        deduped.append(p)
    clean_x = [p[0] for p in deduped]
    clean_y = [p[1] for p in deduped]
    segments, channel_gaps = _contiguous_segments(clean_x, dropped_wavelengths)
    warnings = []
    if negative_y:
        warnings.append("negative_reflectance_nonphysical")
    if nonfinite_y or extreme_y:
        warnings.append("nonfinite_or_extreme_reflectance_dropped")
    if any(b <= 0 for _, b in deduped):
        warnings.append("nonpositive_reflectance_continuum_hazard")
    if not deduped:
        state = "empty_after_cleaning"
    elif negative_y:
        state = "nonphysical_negative_reflectance_flagged"
    elif warnings:
        state = "input_points_dropped"
    else:
        state = "ok"
    qa = {
        "input_points": len(x),
        "accepted_points": len(deduped),
        "dropped": len(x) - len(deduped),
        "nonfinite_wavelength_count": nonfinite_x,
        "out_of_range_wavelength_count": out_of_range_x,
        "nonfinite_reflectance_count": nonfinite_y,
        "extreme_magnitude_reflectance_count": extreme_y,
        "negative_reflectance_count": negative_y,
        "dropped_negative_reflectance_count": negative_y if not allow_negative else 0,
        "allow_negative": bool(allow_negative),
        "negative_reflectance_policy": "dropped" if not allow_negative else "flagged_and_retained_for_traceability",
        "spectral_range": [clean_x[0], clean_x[-1]] if clean_x else None,
        "contiguous_segments": segments,
        "channel_gaps": channel_gaps,
        "channel_gap_count": len(channel_gaps),
        "channel_gap_detection": "dropped_channels_always_split; otherwise local_step_ratio_3_and_absolute_0.008um_working_parameters",
        "physical_input_state": state,
        "warnings": warnings,
    }
    return clean_x, clean_y, qa


def clean(x, y, allow_negative=True):
    """Legacy pair cleaner; optional allow_negative=False drops negative reflectance."""
    cx, cy, _ = clean_with_qa(x, y, allow_negative=allow_negative)
    return cx, cy


def noise_sigma(y):
    """Instrument-noise estimate from second differences (MAD-based)."""
    d2 = [y[i + 1] - 2 * y[i] + y[i - 1] for i in range(1, len(y) - 1)]
    if not d2:
        return 0.0
    med = sorted(d2)[len(d2) // 2]
    mad = sorted(abs(v - med) for v in d2)[len(d2) // 2]
    return mad / 0.6745 / math.sqrt(6)


def local_extrema(x, y, kind="min", min_prominence=0.003, min_points=3, window=None):
    """Valleys/peaks; prominence uses the full enclosing terrain by default
    (window=None). Local windows under-detect broad shallow bands."""
    n = len(y)
    sign = 1 if kind == "min" else -1
    found = []
    for i in range(1, n - 1):
        if sign * y[i] <= sign * y[i - 1] and sign * y[i] <= sign * y[i + 1] and (sign * y[i] < sign * y[i - 1] or sign * y[i] < sign * y[i + 1]):
            lo, hi = (0, n) if window is None else (max(0, i - window), min(n, i + window + 1))
            if kind == "min":
                left_ref = max(y[lo:i]) if i > lo else y[i]
                right_ref = max(y[i + 1:hi]) if i + 1 < hi else y[i]
                prom = min(left_ref - y[i], right_ref - y[i])
            else:
                left_ref = min(y[lo:i]) if i > lo else y[i]
                right_ref = min(y[i + 1:hi]) if i + 1 < hi else y[i]
                prom = min(y[i] - left_ref, y[i] - right_ref)
            if prom >= min_prominence:
                found.append((i, prom))
    merged = []
    for i, prom in found:
        if merged and i - merged[-1][0] < min_points:
            if sign * y[i] < sign * y[merged[-1][0]]:
                merged[-1] = (i, prom)
            continue
        merged.append((i, prom))
    return merged


def upper_continuum(x, y):
    """Upper convex-hull continuum sampled on the input wavelength grid.

    Non-finite pairs are ignored and duplicate wavelengths retain the maximum
    reflectance, which is the physically conservative upper-envelope choice.
    The returned vector always has the input length and order. Empty or
    out-of-domain queries yield NaN instead of being silently dropped.
    """
    if len(x) != len(y):
        raise ValueError(f"axis/record length mismatch: {len(x)} vs {len(y)}")
    maxima = {}
    for xi, yi in zip(x, y):
        if math.isfinite(xi) and math.isfinite(yi):
            maxima[xi] = max(yi, maxima.get(xi, yi))
    points = sorted(maxima.items())
    hull = []
    for point in points:
        while len(hull) >= 2:
            x1, y1 = hull[-2]
            x2, y2 = hull[-1]
            cross = (x2 - x1) * (point[1] - y1) - (y2 - y1) * (point[0] - x1)
            if cross >= 0:
                hull.pop()
            else:
                break
        hull.append(point)
    values = []
    segment = 0
    for xi in x:
        if not math.isfinite(xi) or not hull or xi < hull[0][0] or xi > hull[-1][0]:
            values.append(float("nan"))
            continue
        if len(hull) == 1:
            values.append(hull[0][1])
            continue
        if xi < hull[segment][0]:
            segment = 0
        while segment + 1 < len(hull) - 1 and xi > hull[segment + 1][0]:
            segment += 1
        x1, y1 = hull[segment]
        x2, y2 = hull[segment + 1]
        values.append(y1 + (y2 - y1) * (xi - x1) / (x2 - x1))
    return values


def lower_continuum(x, y):
    """Lower convex-hull continuum for reflectance-peak observations.

    This is the geometric counterpart of :func:`upper_continuum`: duplicate
    wavelengths retain the minimum reflectance and the hull is sampled on the
    original grid.  It is intended for peak prominence, not absorption depth.
    A reflectance maximum alone remains an observation and does not identify a
    saturation, Fresnel, Reststrahlen or other physical mechanism.
    """
    if len(x) != len(y):
        raise ValueError(f"axis/record length mismatch: {len(x)} vs {len(y)}")
    minima = {}
    for xi, yi in zip(x, y):
        if math.isfinite(xi) and math.isfinite(yi):
            minima[xi] = min(yi, minima.get(xi, yi))
    points = sorted(minima.items())
    hull = []
    for point in points:
        while len(hull) >= 2:
            x1, y1 = hull[-2]
            x2, y2 = hull[-1]
            cross = (x2 - x1) * (point[1] - y1) - (y2 - y1) * (point[0] - x1)
            if cross <= 0:
                hull.pop()
            else:
                break
        hull.append(point)
    values = []
    segment = 0
    for xi in x:
        if not math.isfinite(xi) or not hull or xi < hull[0][0] or xi > hull[-1][0]:
            values.append(float("nan"))
            continue
        if len(hull) == 1:
            values.append(hull[0][1])
            continue
        if xi < hull[segment][0]:
            segment = 0
        while segment + 1 < len(hull) - 1 and xi > hull[segment + 1][0]:
            segment += 1
        x1, y1 = hull[segment]
        x2, y2 = hull[segment + 1]
        values.append(y1 + (y2 - y1) * (xi - x1) / (x2 - x1))
    return values


def continuum_cr(x, y, li, ri):
    """CR ratio only where continuum is strictly positive (> 1e-12); else NaN.

    A negative continuum is non-physical for reflectance division and must never
    silently produce a negative CR ratio or negative absorption depth.
    """
    continuum = upper_continuum(x[li:ri + 1], y[li:ri + 1])
    return [
        value / continuum[index] if continuum[index] > 1e-12 else float("nan")
        for index, value in enumerate(y[li:ri + 1])
    ]


def _min_finite_index(values):
    """Deterministic argmin over finite entries only (NaN is never chosen)."""
    finite = [i for i, value in enumerate(values) if math.isfinite(value)]
    if not finite:
        return None
    return min(finite, key=lambda i: values[i])


def band_geometry(x, y, li, ri):
    crs = continuum_cr(x, y, li, ri)
    nonpositive_continuum = any(not math.isfinite(v) for v in crs)
    best = _min_finite_index(crs)
    if best is None:
        best = 0
        depth = 0.0
    else:
        depth = 1 - crs[best]
    raw_best = min(range(li, ri + 1), key=lambda i: y[i])
    return {
        "band_pos": x[li + best],
        "raw_band_pos": x[raw_best],
        "raw_at_endpoint": raw_best in (li, ri),
        "depth": depth,
        "nonpositive_continuum": nonpositive_continuum,
        "full_left": x[li], "full_right": x[ri],
        "width": x[ri] - x[li],
        "left_half_width": x[li + best] - x[li],
        "right_half_width": x[ri] - x[li + best],
        "left_val": y[li], "right_val": y[ri],
        "endpoint_mean": (y[li] + y[ri]) / 2,
        "slope": (y[ri] - y[li]) / (x[ri] - x[li]),
        "cr_at_endpoint": best in (0, len(crs) - 1),
        "continuum_method": "upper_hull_v1",
    }


def shoulder_endpoints(x, y, center_idx, eps=1e-4, frac=0.5, li_bound=None, ri_bound=None):
    """Half-depth narrowing walk (raw domain), confined to the current
    maxima-bracketed window so narrowing never crosses a shared ridge that
    separates two overlapping bands."""
    n = len(y)
    li_bound = 0 if li_bound is None else li_bound
    ri_bound = n - 1 if ri_bound is None else ri_bound
    left_peak = max(y[li_bound:center_idx + 1])
    right_peak = max(y[center_idx:ri_bound + 1])
    depth = min(left_peak - y[center_idx], right_peak - y[center_idx])
    threshold = y[center_idx] + max(eps, frac * depth)
    li = center_idx
    while li > li_bound and y[li] < threshold:
        li -= 1
    ri = center_idx
    while ri < ri_bound and y[ri] < threshold:
        ri += 1
    return max(li_bound, li), min(ri_bound, ri)


def cr_shoulder_endpoints(x, y, li, ri, frac=0.5):
    """Half-depth narrowing in the CR domain (for shoulder bands)."""
    crs = continuum_cr(x, y, li, ri)
    best = _min_finite_index(crs)
    if best is None:
        return li, ri
    threshold = 1 - frac * (1 - crs[best])
    l = best
    while l > 0 and crs[l] < threshold:
        l -= 1
    r = best
    while r < len(crs) - 1 and crs[r] < threshold:
        r += 1
    return li + l, li + r




def cr_subband_split(x, y, li, ri, depth_floor, min_prom=0.004):
    """Split a maxima-bracketed interval into sub-bands when the CR domain
    contains multiple significant internal minima (dense overlapping bands)."""
    if ri - li < 12:
        return []
    # Guard: split only when the RAW spectrum itself has multiple significant
    # valleys in this interval. CR-internal minima alone are common on broad
    # asymmetric bands and must NOT trigger splitting (252 F008/F009 lesson).
    seg_y = y[li:ri + 1]
    raw_valleys = local_extrema(x[li:ri + 1], seg_y, "min", min_prominence=max(0.005, min_prom), min_points=3)
    if len(raw_valleys) < 2:
        return []
    crs = continuum_cr(x, y, li, ri)
    n = len(crs)
    # internal CR minima with prominence (in depth units)
    minima = []
    for i in range(1, n - 1):
        if crs[i] < crs[i - 1] and crs[i] <= crs[i + 1]:
            left_ref = max(crs[:i]) if i else crs[i]
            right_ref = max(crs[i + 1:]) if i < n - 1 else crs[i]
            prom = min(left_ref - crs[i], right_ref - crs[i])
            if prom >= min_prom:
                minima.append(i)
    if len(minima) < 2:
        return []
    # split at CR maxima between consecutive minima
    bounds = []
    for a, b in zip(minima, minima[1:]):
        if b - a < 4:
            continue
        seg = crs[a:b + 1]
        split = a + max(range(len(seg)), key=lambda k: seg[k])
        bounds.append(split)
    if not bounds:
        return []
    points = [0] + bounds + [n - 1]
    out = []
    for a, b in zip(points, points[1:]):
        if b - a >= 4:
            out.append((li + a, li + b))
    return out if len(out) >= 2 else []

def modifier_candidates(geom):
    d, w = geom["depth"], geom["width"]
    mods = []
    if d < 0.04:
        mods.append("weak?")
    if d > 0.20:
        mods.append("strong?")
    if w >= 0.20:
        mods.append("broad?")
    if w <= 0.06:
        mods.append("narrow/sharp?")
    return mods


def mechanism_hint(center):
    """Wavelength-range hints only; always a candidate."""
    hints = [
        (0.4, 0.7, "Fe 电子跃迁/电荷转移（候选）"),
        (0.85, 1.0, "Fe2+ 晶体场（铁氧化物/橄榄石/辉石，候选）"),
        (1.0, 1.3, "Fe2+ 晶体场宽带 / 颜料电子吸收（候选）"),
        (1.35, 1.50, "OH/水 一级倍频区（候选）"),
        (1.6, 1.8, "电子跃迁/有机物倍频（候选，需交叉约束）"),
        (1.85, 2.05, "水吸收区（候选）"),
        (2.05, 2.25, "Al-OH 粘土/云母区（候选）"),
        (2.25, 2.45, "CO3/Mg-OH 碳酸盐与镁质矿物区（候选）"),
    ]
    return [h for a, b, h in hints if a <= center <= b]


def computed_semantic(geom, kind="band"):
    base = (f"an absorption centered at {geom['band_pos']:.4f} microns "
            f"(depth={geom['depth']:.3f}, width={geom['width']:.3f} µm)")
    if kind == "shoulder":
        base += "; CR-domain shoulder (raw minimum at window edge)"
    if geom.get("window_sensitive"):
        base += (f"; window-sensitive position (raw minimum {geom['raw_band_pos']:.4f} µm),"
                 " wide continuum retained for position compatibility")
    return base


def fingerprint(x, y, li, ri):
    return {"left": x[li], "right": x[ri], "point_count": ri - li + 1,
            "points": [[round(x[i], 6), round(y[i], 6)] for i in range(li, ri + 1)]}


def make_band(x, y, li, ri, depth_floor, kind="band"):
    """Wide maxima-bracketed geometry is primary (matches adjudicated library
    practice); a half-depth narrowed alternative is attached when compatible
    (R4). Narrowing never replaces the primary window, because continuum
    geometry of overlapping/asymmetric bands depends on it."""
    wide = band_geometry(x, y, li, ri)
    wide["window_sensitive"] = False
    alternative = None
    nli, nri = shoulder_endpoints(x, y, min(range(li, ri + 1), key=lambda i: y[i]), li_bound=li, ri_bound=ri)
    if nri - nli >= 2 and (nli, nri) != (li, ri):
        narrow = band_geometry(x, y, nli, nri)
        if not narrow["cr_at_endpoint"] and abs(narrow["band_pos"] - wide["band_pos"]) <= CENTER_TOLERANCE:
            alternative = {"endpoints": [narrow["full_left"], narrow["full_right"]],
                           "band_pos": narrow["band_pos"], "depth": round(narrow["depth"], 5),
                           "width": round(narrow["width"], 5), "rule": "half_depth"}
            qli, qri = shoulder_endpoints(x, y, min(range(li, ri + 1), key=lambda i: y[i]), frac=0.75, li_bound=li, ri_bound=ri)
            if qri - qli >= 2 and (qli, qri) != (nli, nri):
                quarter = band_geometry(x, y, qli, qri)
                if not quarter["cr_at_endpoint"] and abs(quarter["band_pos"] - wide["band_pos"]) <= CENTER_TOLERANCE:
                    out_quarter = {"endpoints": [quarter["full_left"], quarter["full_right"]],
                                   "band_pos": quarter["band_pos"], "depth": round(quarter["depth"], 5),
                                   "width": round(quarter["width"], 5), "rule": "three_quarter_depth"}
                    alternative = {"half_depth": alternative, "three_quarter_depth": out_quarter}
            narrowing = "half_depth_alternative_available"
        else:
            wide["window_sensitive"] = True
            narrowing = "wide_window_retained_position_compatibility"
    else:
        narrowing = "unchanged"
    geom = wide
    status = "ok"
    if geom["cr_at_endpoint"]:
        status = "edge_artifact_candidate" if geom["depth"] < 0.05 else "geometry_unresolved"
    if geom.get("nonpositive_continuum"):
        status = "geometry_unresolved"
    if geom["depth"] < depth_floor and status != "geometry_unresolved":
        status = "noise_level"
    out = {
        "type": kind, "center": geom["band_pos"], "raw_band_pos": geom["raw_band_pos"],
        "endpoints": [geom["full_left"], geom["full_right"]],
        "depth": round(geom["depth"], 5), "width": round(geom["width"], 5),
        "status": status,
        "raw_at_endpoint": geom["raw_at_endpoint"],
        "window_sensitive": geom["window_sensitive"],
        "narrowing": narrowing,
        "modifier_candidates": modifier_candidates(geom),
        "mechanism_candidates": mechanism_hint(geom["band_pos"]),
        "computed_semantic": computed_semantic(geom, kind),
        "fingerprint": fingerprint(x, y, li, ri),
    }
    if alternative:
        out["alternative_geometry"] = alternative
    out["library_vector"] = {"method": "endpoint_windows", "center": geom["band_pos"],
                             "continuum_method": "linear_endpoint_ratio",
                             "depth_definition": "1-min(reflectance/continuum)",
                             "band_pos": geom["band_pos"], "cr_band_pos": geom["band_pos"],
                             "raw_band_pos": geom["raw_band_pos"], "cr_depth": geom["depth"],
                             "depth": geom["depth"], "full_left": geom["full_left"],
                             "full_right": geom["full_right"], "width": geom["width"],
                             "cr_at_endpoint": geom["cr_at_endpoint"], "raw_at_endpoint": geom["raw_at_endpoint"],
                             "left_val": geom["left_val"], "right_val": geom["right_val"],
                             "endpoint_mean": geom["endpoint_mean"], "slope": geom["slope"]}
    return out


def detect_shoulders(x, y, valleys, peaks, depth_floor, max_depth=0.10):
    """R3: internal CR minima on monotonic wings between extrema.

    Weak shoulders only: depth above max_depth belongs to a main band's wing
    morphology, not a shoulder. All shoulder detections remain low-confidence
    candidates; precise shoulder intervals come from the anchored mode
    (expert-stated center + automatic boundary), not from free detection.
    """
    out = []
    extrema = sorted([i for i, _ in valleys] + [i for i, _ in peaks])
    for a, b in zip(extrema, extrema[1:]):
        if b - a < 8:
            continue
        has_valley = any(a < i < b for i, _ in valleys)
        if has_valley:
            continue
        crs = continuum_cr(x, y, a, b)
        best = _min_finite_index(crs)
        if best is None or any(not math.isfinite(v) for v in crs):
            continue
        if best in (0, len(crs) - 1):
            continue
        depth = 1 - crs[best]
        if not depth_floor <= depth <= max_depth:
            continue
        # position must be interior by >2 channels on both sides
        if best < 3 or best > len(crs) - 4:
            continue
        li, ri = cr_shoulder_endpoints(x, y, a, b)
        if ri - li < 2:
            li, ri = a, b
        band = make_band(x, y, li, ri, depth_floor, kind="shoulder")
        if band["status"] in ("ok", "geometry_unresolved"):
            band["status"] = "shoulder_candidate"
            out.append(band)
    return out


def smooth(y, k=7):
    """Light moving average for STRUCTURE detection only; geometry stays raw."""
    out = []
    for i in range(len(y)):
        a, b = max(0, i - k // 2), min(len(y), i + k // 2 + 1)
        out.append(sum(y[a:b]) / (b - a))
    return out


def anchored_band(x, y, center, depth_floor, half_window=0.025, center_tolerance=CENTER_TOLERANCE):
    """Anchored mode: expert-stated center -> automatic boundaries.

    Local window around the stated center, internal CR minimum, CR half-depth
    narrowing, position-compatibility against the REQUESTED center. Dual-track
    position is always recorded (requested_center vs measured band_pos).
    This is the mode that recovers weak shoulders on strong absorption wings
    (e.g. 0.409/0.676 um on Cobalt violet) that free detection cannot bracket.
    """
    n = len(x)

    def unresolved_sparse():
        return {
            "type": "band", "requested_center": center,
            "center": None, "raw_band_pos": None,
            "endpoints": [], "depth": 0.0, "width": 0.0,
            "status": "geometry_unresolved_insufficient_unique_wavelengths",
            "raw_at_endpoint": None, "position_compatible": False,
            "geometry_status_before_noise": "geometry_unresolved_insufficient_unique_wavelengths",
            "window_sensitive": True, "narrowing": "anchored_cr_half_depth",
            "modifier_candidates": [], "mechanism_candidates": [],
            "computed_semantic": "geometry unresolved: insufficient unique wavelengths in the local window",
            "fingerprint": None,
        }

    def unresolved_continuum():
        return {
            "type": "band", "requested_center": center,
            "center": None, "raw_band_pos": None,
            "endpoints": [], "depth": 0.0, "width": 0.0,
            "status": "geometry_unresolved_nonpositive_continuum",
            "raw_at_endpoint": None, "position_compatible": False,
            "geometry_status_before_noise": "geometry_unresolved_nonpositive_continuum",
            "window_sensitive": True, "narrowing": "anchored_cr_half_depth",
            "modifier_candidates": [], "mechanism_candidates": [],
            "computed_semantic": "geometry unresolved: non-positive continuum or non-finite continuum ratio in local window",
            "fingerprint": None,
        }

    if n < 2:
        return unresolved_sparse()
    best = None
    # shrink the initial window until an interior CR minimum emerges: including
    # a reflectance peak in the window can erase a weak shoulder's CR minimum.
    for hw in (half_window, half_window * 0.6, half_window * 0.36):
        li = max(0, min(range(n), key=lambda i: abs(x[i] - (center - hw))))
        ri = min(n - 1, min(range(n), key=lambda i: abs(x[i] - (center + hw))))
        if ri - li < 4:
            continue
        crs = continuum_cr(x, y, li, ri)
        candidate = _min_finite_index(crs)
        if candidate is not None and candidate not in (0, len(crs) - 1):
            best = candidate
            break
    if best is None:
        li = max(0, min(range(n), key=lambda i: abs(x[i] - (center - half_window))))
        ri = min(n - 1, min(range(n), key=lambda i: abs(x[i] - (center + half_window))))
        crs = continuum_cr(x, y, li, ri)
        best = _min_finite_index(crs) or 0
    if ri <= li:
        return unresolved_sparse()
    if any(not math.isfinite(v) for v in crs):
        return unresolved_continuum()
    band_pos = x[li + best]
    nli, nri = cr_shoulder_endpoints(x, y, li, ri)
    if nri - nli >= 2 and best not in (0, len(crs) - 1):
        li, ri = nli, nri
    geom = band_geometry(x, y, li, ri)
    if geom.get("nonpositive_continuum"):
        return unresolved_continuum()
    compatible = abs(geom["band_pos"] - center) <= center_tolerance
    status = "ok"
    if geom["cr_at_endpoint"]:
        status = "geometry_unresolved"
    elif not compatible:
        status = "position_mismatch_review"
    status_before_noise = status
    if geom["depth"] < depth_floor:
        status = "noise_level"
    geom["window_sensitive"] = not compatible
    return {
        "type": "band", "requested_center": center,
        "center": geom["band_pos"], "raw_band_pos": geom["raw_band_pos"],
        "endpoints": [geom["full_left"], geom["full_right"]],
        "depth": round(geom["depth"], 5), "width": round(geom["width"], 5),
        "status": status, "raw_at_endpoint": geom["raw_at_endpoint"],
        "position_compatible": compatible,
        "geometry_status_before_noise": status_before_noise,
        "window_sensitive": geom["window_sensitive"], "narrowing": "anchored_cr_half_depth",
        "modifier_candidates": modifier_candidates(geom),
        "mechanism_candidates": mechanism_hint(geom["band_pos"]),
        "computed_semantic": computed_semantic(geom),
        "fingerprint": fingerprint(x, y, li, ri),
    }


def analyze(x, y, min_prominence=0.003, allow_negative=True):
    n_input = len(x)
    x, y, qa = clean_with_qa(x, y, allow_negative=allow_negative)
    x = list(x); y = list(y)
    if not x:
        qa.update({"noise_sigma": 0.0, "depth_floor_3sigma": round(min_prominence, 5)})
        return {
            "coverage": None, "points": 0,
            "cramm_candidates": [],
            "input_qa": qa,
            "detection": {"min_prominence": min_prominence, "overlap_rule": "maxima_bracketed_first",
                          "shoulder_rule": "cr_wing_internal_minimum", "narrowing_rule": "half_depth_with_position_check",
                          "center_tolerance_um": CENTER_TOLERANCE},
            "bands": [], "peak_positions": [], "peaks": [], "trend_regions": [],
            "disclaimer": "No physically cleanable wavelength-reflectance pairs remained after input QA.",
        }
    ys = smooth(y)
    sigma = noise_sigma(y)
    median_level = abs(sorted(y)[len(y) // 2]) or 1.0
    depth_floor = max(min_prominence, 3 * sigma / median_level)
    # structure (valleys/peaks/wings) is detected on the smoothed spectrum;
    # all geometry and fingerprints are computed on the raw spectrum.
    valleys = local_extrema(x, ys, "min", min_prominence)
    peaks = local_extrema(x, ys, "max", min_prominence)
    peak_idx = [i for i, _ in peaks]
    features = []
    for idx, prom in valleys:
        # R2: bracket by neighboring significant maxima first
        left_candidates = [p for p in peak_idx if p < idx]
        right_candidates = [p for p in peak_idx if p > idx]
        li = left_candidates[-1] if left_candidates else max(0, idx - 30)
        ri = right_candidates[0] if right_candidates else min(len(x) - 1, idx + 30)
        if ri - li < 4:
            continue
        subbands = cr_subband_split(x, y, li, ri, depth_floor, min_prom=float(__import__("os").environ.get("SPLIT_PROM", "0.008"))) if __import__("os").environ.get("SPECTRAL_SPLIT") == "1" else []
        if subbands:
            for sli, sri in subbands:
                features.append(make_band(x, y, sli, sri, depth_floor))
        else:
            features.append(make_band(x, y, li, ri, depth_floor))
    # R3: shoulders on monotonic wings
    features.extend(detect_shoulders(x, y, valleys, peaks, depth_floor))

    # deduplicate only true duplicates: same center AND strongly overlapping intervals
    features.sort(key=lambda f: f["center"])
    merged = []
    for f in features:
        if merged:
            prev = merged[-1]
            same_center = abs(f["center"] - prev["center"]) <= CENTER_TOLERANCE
            la, ra = prev["endpoints"]; lb, rb = f["endpoints"]
            overlap = min(ra, rb) - max(la, lb)
            span = min(ra - la, rb - lb)
            if same_center and span > 0 and overlap / span > 0.6:
                if f["depth"] > prev["depth"]:
                    merged[-1] = f
                continue
        merged.append(f)
    features = merged

    regions = []
    if len(x) > 10:
        mid = len(x) // 2
        for a, b in ((0, mid), (mid, len(x) - 1)):
            xs, ys = x[a:b + 1], y[a:b + 1]
            n = len(xs)
            mx = sum(xs) / n; my = sum(ys) / n
            num = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
            den = sum((xs[i] - mx) ** 2 for i in range(n))
            slope = num / den if den else None
            regions.append({"interval": [xs[0], xs[-1]], "slope": slope, "mean_reflectance": my})
    cramm_candidates = []
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
        import cramm_rules
        if (cramm_rules.CRAMM_DATA / "rf.json").is_file():
            cramm_candidates = cramm_rules.match_rules(features)[:5]
    except Exception:
        cramm_candidates = []
    return {
        "coverage": [x[0], x[-1]], "points": len(x),
        "cramm_candidates": cramm_candidates,
        "input_qa": {**qa,
                     "noise_sigma": round(sigma, 6),
                     "depth_floor_3sigma": round(depth_floor, 5)},
        "detection": {"min_prominence": min_prominence, "overlap_rule": "maxima_bracketed_first",
                      "shoulder_rule": "cr_wing_internal_minimum", "narrowing_rule": "half_depth_with_position_check",
                      "center_tolerance_um": CENTER_TOLERANCE},
        "bands": features,
        "peak_positions": [x[i] for i, _ in peaks],
        "peaks": [{"center": x[i], "prominence": round(prom, 5), "reflectance": round(y[i], 5)} for i, prom in peaks],
        "trend_regions": regions,
        "disclaimer": "All features and mechanism hints are candidates for expert adjudication, not final assignments.",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--record")
    ap.add_argument("--axis")
    ap.add_argument("--xy")
    ap.add_argument("--out")
    ap.add_argument("--min-prominence", type=float, default=0.003)
    ap.add_argument("--centers", help="comma-separated expert-stated centers (um) for anchored mode")
    ap.add_argument("--reject-negative", action="store_true", help="drop negative reflectance points during input QA")
    args = ap.parse_args()
    if args.xy:
        vals = numeric_values(args.xy, first_column_only=False)
        x, y = vals[0::2], vals[1::2]
    else:
        x = numeric_values(args.axis)
        y = numeric_values(args.record)
    report = analyze(x, y, args.min_prominence, allow_negative=not args.reject_negative)
    if args.centers and report["points"] > 0:
        cx, cy = clean(x, y, allow_negative=not args.reject_negative)
        sigma = noise_sigma(list(cy))
        median_level = sorted(cy)[len(cy) // 2] or 1.0
        floor = max(args.min_prominence, 3 * sigma / median_level)
        report["anchored_bands"] = [anchored_band(list(cx), list(cy), float(c), floor)
                                    for c in args.centers.split(",") if c.strip()]
        print(json.dumps({"anchored": [{"requested": b["requested_center"], "band_pos": round(b["center"], 4),
                                        "endpoints": [round(v, 4) for v in b["endpoints"]],
                                        "depth": b["depth"], "status": b["status"]} for b in report["anchored_bands"]]},
                         ensure_ascii=False, indent=2))
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print("written:", args.out)
    print(json.dumps({"points": report["points"], "input_qa": report["input_qa"], "bands": len(report["bands"]),
                      "centers": [round(b["center"], 4) for b in report["bands"]],
                      "statuses": {b["status"]: sum(1 for f in report["bands"] if f["status"] == b["status"]) for b in report["bands"]}},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
