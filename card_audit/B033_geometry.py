#!/usr/bin/env python3
"""Deterministic geometry helpers for the reviewed B033 record corrections."""
import bisect
import math
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "spectral-features"))
import analyze as A


def numeric_values(path):
    values = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            values.append(float(line.strip().split()[0]))
        except ValueError:
            pass
    return values


def nearest(x, target):
    i = bisect.bisect_left(x, target)
    candidates = [j for j in (i - 1, i) if 0 <= j < len(x)]
    return min(candidates, key=lambda j: abs(x[j] - target))


def band_geometry(x, y, center, left, right):
    li, ri = nearest(x, left), nearest(x, right)
    if not (li < ri):
        raise ValueError("invalid band endpoint order")
    left, right = x[li], x[ri]
    if any(not math.isfinite(y[i]) or not math.isfinite(x[i]) for i in range(li, ri + 1)):
        raise ValueError("non-finite reflectance or wavelength in band interval")
    continuum_values = A.upper_continuum(x[li:ri + 1], y[li:ri + 1])
    continuum = {i: value for i, value in zip(range(li, ri + 1), continuum_values)}
    cr_values = []
    for i in range(li, ri + 1):
        if not math.isfinite(continuum[i]) or continuum[i] <= 0:
            raise ValueError("non-positive or non-finite continuum")
        cr_values.append((y[i] / continuum[i], i))
    band_pos_index = min(range(li, ri + 1), key=lambda i: y[i])
    cr_pos_index = min(cr_values)[1]
    cr_min = y[cr_pos_index] / continuum[cr_pos_index]
    left_val, right_val = y[li], y[ri]
    endpoint_mean = (left_val + right_val) / 2
    raw_band_pos = x[band_pos_index]
    raw_band_min = y[band_pos_index]
    raw_depth = (endpoint_mean - raw_band_min) / endpoint_mean
    cr_depth = 1 - cr_min
    band_pos = x[cr_pos_index]
    left_half = band_pos - left
    right_half = right - band_pos
    return {
        "method": "endpoint_windows", "center": center,
        "continuum_method": "upper_hull_v1",
        "depth_definition": "1-min(reflectance/continuum)",
        "band_pos": band_pos, "center_offset": band_pos - center,
        "cr_band_pos": band_pos, "center_offset_cr": band_pos - center,
        "cr_min": cr_min, "cr_depth": cr_depth,
        "cr_at_endpoint": cr_pos_index in (li, ri),
        "raw_at_endpoint": band_pos_index in (li, ri),
        "raw_band_pos": raw_band_pos, "raw_band_min": raw_band_min,
        "raw_depth_endpoint_mean": raw_depth,
        "observed_reflectance": y[cr_pos_index], "band_min": round(y[cr_pos_index], 4),
        "depth": cr_depth, "full_left": left, "full_right": right, "width": right - left,
        "left_val": left_val, "right_val": right_val, "endpoint_mean": endpoint_mean,
        "ratio": right_val / left_val, "slope": (right_val - left_val) / (right - left),
        "abs_slope": abs((right_val - left_val) / (right - left)),
        "left_half_width": left_half, "right_half_width": right_half,
        "half_width_ratio": left_half / right_half if right_half else None,
    }


def linear_endpoint_band_geometry(x, y, center, left, right):
    """Reviewed band geometry with the declared linear-endpoint CR continuum."""
    li, ri = nearest(x, left), nearest(x, right)
    if not (li < ri):
        raise ValueError("invalid band endpoint order")
    left, right = x[li], x[ri]
    if any(not math.isfinite(y[i]) or not math.isfinite(x[i]) for i in range(li, ri + 1)):
        raise ValueError("non-finite reflectance or wavelength in band interval")
    left_val, right_val = y[li], y[ri]
    continuum = {
        i: left_val + (right_val - left_val) * (x[i] - left) / (right - left)
        for i in range(li, ri + 1)
    }
    if any(not math.isfinite(value) or value <= 0 for value in continuum.values()):
        raise ValueError("non-positive or non-finite continuum")
    cr_values = [(y[i] / continuum[i], i) for i in range(li, ri + 1)]
    cr_min, cr_pos_index = min(cr_values)
    band_pos_index = min(range(li, ri + 1), key=lambda i: y[i])
    band_pos, raw_band_pos = x[cr_pos_index], x[band_pos_index]
    raw_band_min = y[band_pos_index]
    endpoint_mean = (left_val + right_val) / 2
    cr_depth = 1.0 - cr_min
    left_half, right_half = band_pos - left, right - band_pos
    return {
        "method": "endpoint_windows", "center": center,
        "continuum_method": "linear_endpoint_ratio",
        "depth_definition": "1-min(reflectance/continuum)",
        "band_pos": band_pos, "center_offset": band_pos - center,
        "cr_band_pos": band_pos, "center_offset_cr": band_pos - center,
        "cr_min": cr_min, "cr_depth": cr_depth,
        "cr_at_endpoint": cr_pos_index in (li, ri),
        "raw_at_endpoint": band_pos_index in (li, ri),
        "raw_band_pos": raw_band_pos, "raw_band_min": raw_band_min,
        "raw_depth_endpoint_mean": (endpoint_mean - raw_band_min) / endpoint_mean,
        "observed_reflectance": y[cr_pos_index], "band_min": round(y[cr_pos_index], 4),
        "depth": cr_depth, "full_left": left, "full_right": right, "width": right - left,
        "left_val": left_val, "right_val": right_val, "endpoint_mean": endpoint_mean,
        "ratio": right_val / left_val, "slope": (right_val - left_val) / (right - left),
        "abs_slope": abs((right_val - left_val) / (right - left)),
        "left_half_width": left_half, "right_half_width": right_half,
        "half_width_ratio": left_half / right_half if right_half else None,
    }


def band_geometry_by_method(x, y, center, left, right, continuum_method=None):
    """Dispatch only to an explicitly supported reviewed continuum protocol."""
    method = continuum_method or "linear_endpoint_ratio"
    if method == "linear_endpoint_ratio":
        return linear_endpoint_band_geometry(x, y, center, left, right)
    if method == "upper_hull_v1":
        return band_geometry(x, y, center, left, right)
    raise ValueError(f"unsupported reviewed band continuum method: {method}")


def edge_transition_geometry(x, y, center, left, right, side_window=0.05):
    """Electronic absorption-edge transition vector over the endpoint interval.

    Side medians are taken over the outside plateau windows [L-w, L] and [R, R+w]
    (v2 documented rule; legacy v1 fingerprints were built by an unaudited builder,
    so small numeric drift vs very old vectors is possible and recorded in
    source_provenance.geometry_algorithm).
    """
    li, ri = nearest(x, left), nearest(x, right)
    if not (li < ri):
        raise ValueError("invalid edge endpoint order")
    left, right = x[li], x[ri]
    def band(a, b):
        vals = [yv for xv, yv in zip(x, y) if a <= xv <= b and yv > -1e30 and np.isfinite(yv)]
        if not vals:
            raise ValueError("empty edge side window")
        return float(np.median(vals))
    left_median = band(max(x[0], left - side_window), left)
    right_median = band(right, min(x[-1], right + side_window))
    delta = right_median - left_median
    obs_i = nearest(x, center)
    slopes = [( (y[k + 1] - y[k]) / (x[k + 1] - x[k]), (x[k + 1] + x[k]) / 2 ) for k in range(li, ri) if x[k + 1] > x[k] and y[k] > -1e30 and y[k + 1] > -1e30]
    max_slope, max_slope_wavelength = (0.0, (left + right) / 2)
    absolute_max_slope, absolute_max_slope_wavelength = (0.0, (left + right) / 2)
    if slopes:
        absolute_max_slope, absolute_max_slope_wavelength = max(slopes, key=lambda item: abs(item[0]))
        direction = "rising" if delta >= 0 else "falling"
        consistent = [item for item in slopes if (item[0] > 0 if direction == "rising" else item[0] < 0)]
        if consistent:
            max_slope, max_slope_wavelength = max(consistent, key=lambda item: abs(item[0]))
        else:
            max_slope, max_slope_wavelength = absolute_max_slope, absolute_max_slope_wavelength
    direction = "rising" if delta >= 0 else "falling"
    dominant_direction = "rising" if absolute_max_slope > 0 else "falling" if absolute_max_slope < 0 else "flat"
    direction_consistent = dominant_direction == direction or dominant_direction == "flat"
    return {
        "method": "edge_transition", "center": center,
        "observed_reflectance": float(y[obs_i]),
        "left_median": left_median, "right_median": right_median,
        "delta": delta, "amplitude": abs(delta),
        "side_window_definition": "outside_plateau_median",
        "side_window": side_window,
        "left_window": [max(x[0], left - side_window), left],
        "right_window": [right, min(x[-1], right + side_window)],
        "direction": "rising" if delta >= 0 else "falling",
        "edge_start": left, "edge_end": right, "edge_width": right - left,
        "max_slope": float(max_slope),
        "max_slope_wavelength": float(max_slope_wavelength),
        "absolute_max_slope": float(absolute_max_slope),
        "absolute_max_slope_wavelength": float(absolute_max_slope_wavelength),
        "dominant_slope_direction": dominant_direction,
        "platform_direction_consistent_with_dominant_slope": direction_consistent,
        "direction_competing_extreme": not direction_consistent,
        "edge_span_reflectance": float(y[ri] - y[li]),
    }


def peak_geometry_endpoint_cr(x, y, center, left, right):
    """Peak prominence from max(CR)-1 on the linear endpoint continuum."""
    li, ri = nearest(x, left), nearest(x, right)
    if not (li < ri):
        raise ValueError("invalid peak endpoint order")
    left, right = x[li], x[ri]
    if any(not math.isfinite(y[i]) or not math.isfinite(x[i]) for i in range(li, ri + 1)):
        raise ValueError("non-finite reflectance or wavelength in peak interval")
    # Reflectance-peak morphology uses the straight line between the raw
    # reflectance values at the two fingerprint endpoints.  The upper hull is
    # an absorption-minimum convention and must not be substituted here.
    continuum_values = [
        y[li] + (y[ri] - y[li]) * (x[i] - left) / (right - left)
        for i in range(li, ri + 1)
    ]
    continuum = {i: value for i, value in zip(range(li, ri + 1), continuum_values)}
    cr_values = []
    for i in range(li, ri + 1):
        if not math.isfinite(continuum[i]) or continuum[i] <= 0:
            raise ValueError("non-positive or non-finite peak continuum")
        cr_values.append((y[i] / continuum[i], i))
    cr_peak, peak_index = max(cr_values)
    prominence = cr_peak - 1.0
    if prominence <= 0:
        raise ValueError("no positive peak prominence")
    threshold = 1.0 + prominence / 2.0
    cr_by_index = dict((i, cr) for cr, i in cr_values)
    left_candidates = [i for i in range(li + 1, peak_index + 1) if cr_by_index[i - 1] < threshold <= cr_by_index[i]]
    right_candidates = [i for i in range(peak_index + 1, ri + 1) if cr_by_index[i - 1] > threshold >= cr_by_index[i]]
    if not left_candidates or not right_candidates:
        raise ValueError("peak half-height flanks unresolved")
    left_index, right_index = left_candidates[-1], right_candidates[0]
    left_half = x[peak_index] - x[left_index]
    right_half = x[right_index] - x[peak_index]
    raw_peak_index = max(range(li, ri + 1), key=lambda i: y[i])
    return {
        "method": "peak",
        "geometry_model": "endpoint_linear_continuum_cr_max",
        "continuum_method": "fingerprint_endpoint_linear_v1",
        "prominence_definition": "max(reflectance/continuum)-1",
        "center": center,
        "peak_pos": x[peak_index],
        "center_offset": x[peak_index] - center,
        "peak_val": cr_peak,
        "base_val": 1.0,
        "prominence": prominence,
        "relative_prominence": prominence / cr_peak,
        "cr_peak": cr_peak,
        "raw_peak_pos": x[raw_peak_index],
        "raw_peak_val": y[raw_peak_index],
        "continuum_at_peak": continuum[peak_index],
        "half_left": x[left_index],
        "half_right": x[right_index],
        "width": x[right_index] - x[left_index],
        "left_half_width": left_half,
        "right_half_width": right_half,
        "half_width_ratio": left_half / right_half if right_half else None,
        "full_left": left,
        "full_right": right,
        "left_val": y[li],
        "right_val": y[ri],
        "endpoint_mean": (y[li] + y[ri]) / 2,
        "cr_at_endpoint": peak_index in (li, ri),
    }


def fingerprint_shoulder_geometry(x, y, center, left, right):
    """Describe a local CR wing/shoulder without asserting an independent peak."""
    li, ri = nearest(x, left), nearest(x, right)
    if not li < ri:
        raise ValueError("invalid shoulder endpoint order")
    left, right = x[li], x[ri]
    xx = x[li:ri + 1]
    yy = y[li:ri + 1]
    if len(xx) < 5:
        raise ValueError("insufficient shoulder fingerprint coverage")
    continuum = [
        yy[0] + (yy[-1] - yy[0]) * (value - left) / (right - left)
        for value in xx
    ]
    if any(not math.isfinite(value) or value <= 1e-12 for value in continuum):
        raise ValueError("non-positive shoulder continuum")
    cr = [value / continuum[index] for index, value in enumerate(yy)]
    max_index = max(range(len(cr)), key=lambda index: cr[index])
    min_index = min(range(len(cr)), key=lambda index: cr[index])
    raw_max_index = max(range(len(yy)), key=lambda index: yy[index])
    differences = [yy[index + 1] - yy[index] for index in range(len(yy) - 1)]
    return {
        "method": "local_CR_shoulder_morphology",
        "geometry_model": "fingerprint_endpoint_linear_CR_wing_morphology_v1",
        "continuum_method": "fingerprint_endpoint_linear_v1",
        "center": center,
        "fingerprint_interval": [left, right],
        "point_count": len(xx),
        "raw_start_val": yy[0], "raw_end_val": yy[-1],
        "raw_monotonic_fraction": sum(value > 0 for value in differences) / len(differences),
        "raw_direction": "increasing" if yy[-1] >= yy[0] else "decreasing",
        "raw_max_pos": xx[raw_max_index], "raw_max_val": yy[raw_max_index],
        "raw_max_at_endpoint": raw_max_index in (0, len(xx) - 1),
        "cr_morphology_max_pos": xx[max_index], "cr_morphology_max": cr[max_index],
        "cr_morphology_prominence": cr[max_index] - 1.0,
        "cr_morphology_min_pos": xx[min_index], "cr_morphology_min": cr[min_index],
        "cr_morphology_range": max(cr) - min(cr),
        "cr_morphology_max_at_endpoint": max_index in (0, len(xx) - 1),
        "cr_morphology_max_offset": None if not isinstance(center, (int, float)) else xx[max_index] - center,
        "independent_reflectance_peak_implied": False,
        "secondary_absorption_center_implied": False,
        "mechanism_evaluated": False,
    }


def peak_geometry(x, y, center):
    candidates = [i for i, a in enumerate(x) if center - 0.02 <= a <= center + 0.02 and y[i] > -1e30]
    peak_index = max(candidates, key=lambda i: y[i])
    base_index = nearest(x, center - 0.06)
    peak_val, base_val = y[peak_index], y[base_index]
    prominence = peak_val - base_val
    if prominence <= 0:
        raise ValueError("no positive peak prominence")
    threshold = base_val + prominence / 2
    left_candidates = [i for i in range(base_index, peak_index) if y[i - 1] < threshold <= y[i]]
    right_limit = nearest(x, center + 0.06)
    right_candidates = [i for i in range(peak_index + 1, right_limit + 1) if y[i - 1] > threshold >= y[i]]
    if not left_candidates or not right_candidates:
        raise ValueError("peak half-height flanks unresolved")
    left_index, right_index = left_candidates[0], right_candidates[0]
    left_half = x[peak_index] - x[left_index]
    right_half = x[right_index] - x[peak_index]
    return {
        "method": "peak", "center": center, "peak_pos": x[peak_index],
        "center_offset": x[peak_index] - center, "peak_val": peak_val, "base_val": base_val,
        "prominence": prominence, "relative_prominence": prominence / peak_val,
        "half_left": x[left_index], "half_right": x[right_index], "width": x[right_index] - x[left_index],
        "left_half_width": left_half, "right_half_width": right_half,
        "half_width_ratio": left_half / right_half if right_half else None,
    }
