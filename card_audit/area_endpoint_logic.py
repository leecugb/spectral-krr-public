#!/usr/bin/env python3
"""Experimental dynamic-CR area profiles for endpoint-boundary auditing.

These functions are diagnostic only. They do not select or write production endpoints.
"""
from B033_geometry import nearest
import numpy as np


def continuum_removed(x, y, left_index, right_index):
    if not 0 <= left_index < right_index < len(x) or len(x) != len(y):
        raise ValueError("invalid continuum bounds")
    left, right = x[left_index], x[right_index]
    values = []
    for index in range(left_index, right_index + 1):
        fraction = (x[index] - left) / (right - left)
        continuum = y[left_index] + fraction * (y[right_index] - y[left_index])
        if continuum <= 0:
            raise ValueError("non-positive continuum")
        values.append(y[index] / continuum)
    return values


def area_between(x, y, continuum_left, continuum_right, area_left, area_right):
    """Integrate signed, positive, and negative 1-CR areas by wavelength."""
    cr = continuum_removed(x, y, continuum_left, continuum_right)
    start = max(continuum_left, area_left)
    end = min(continuum_right, area_right)
    if start >= end:
        return {"signed": 0.0, "positive": 0.0, "negative": 0.0}
    xs, positive, negative = x[start:end + 1], [1 - value for value in cr[start - continuum_left:end - continuum_left + 1]], [value - 1 for value in cr[start - continuum_left:end - continuum_left + 1]]
    signed = positive
    totals = {"signed": 0.0, "positive": 0.0, "negative": 0.0}
    for index in range(len(xs) - 1):
        width = xs[index + 1] - xs[index]
        totals["signed"] += width * (signed[index] + signed[index + 1]) / 2
        totals["positive"] += width * (max(positive[index], 0) + max(positive[index + 1], 0)) / 2
        totals["negative"] += width * (max(negative[index], 0) + max(negative[index + 1], 0)) / 2
    return totals


def dynamic_area_profile(x, y, center, fixed_endpoint, side, search_left, search_right):
    """Expand from center while holding the opposite continuum endpoint fixed."""
    center_index = nearest(x, center)
    fixed_index = nearest(x, fixed_endpoint)
    if side == "L":
        candidates = np.arange(center_index, nearest(x, search_left) - 1, -1, dtype=int)
    elif side == "R":
        candidates = np.arange(center_index, nearest(x, search_right) + 1, dtype=int)
    else:
        raise ValueError("side must be L or R")
    if len(candidates) == 0:
        return []
    x_array, y_array = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    start = int(candidates.min()) if side == "L" else center_index
    end = center_index if side == "L" else int(candidates.max())
    xs, ys = x_array[start:end + 1], y_array[start:end + 1]
    candidate_x, candidate_y = x_array[candidates], y_array[candidates]
    if np.any(candidate_y <= 0) or y_array[fixed_index] <= 0:
        raise ValueError("non-positive continuum")
    if side == "L":
        fraction = (xs[None, :] - candidate_x[:, None]) / (x_array[fixed_index] - candidate_x[:, None])
        continuum = candidate_y[:, None] + fraction * (y_array[fixed_index] - candidate_y[:, None])
        segment_start = np.arange(start, end)[None, :]
        mask = segment_start >= candidates[:, None]
    else:
        fraction = (xs[None, :] - x_array[fixed_index]) / (candidate_x[:, None] - x_array[fixed_index])
        continuum = y_array[fixed_index] + fraction * (candidate_y[:, None] - y_array[fixed_index])
        segment_end = np.arange(start + 1, end + 1)[None, :]
        mask = segment_end <= candidates[:, None]
    cr = ys[None, :] / continuum
    widths = np.diff(xs)[None, :]
    signed = (widths * ((1 - cr[:, :-1]) + (1 - cr[:, 1:])) / 2) * mask
    positive = (widths * (np.maximum(1 - cr[:, :-1], 0) + np.maximum(1 - cr[:, 1:], 0)) / 2) * mask
    negative = (widths * (np.maximum(cr[:, :-1] - 1, 0) + np.maximum(cr[:, 1:] - 1, 0)) / 2) * mask
    return [{"index": int(index), "wavelength": x[index], "signed": float(signed[row].sum()), "positive": float(positive[row].sum()), "negative": float(negative[row].sum())} for row, index in enumerate(candidates)]


def local_extrema(profile, field="signed", tolerance=1e-12):
    extrema = []
    for index in range(1, len(profile) - 1):
        previous, current, following = profile[index - 1][field], profile[index][field], profile[index + 1][field]
        if current > previous + tolerance and current > following + tolerance:
            kind = "max"
        elif current < previous - tolerance and current < following - tolerance:
            kind = "min"
        else:
            continue
        extrema.append({"wavelength": profile[index]["wavelength"], "index": profile[index]["index"], "kind": kind, "area": current})
    return extrema


def area_convergence(profile):
    """Describe positive-area growth convergence without requiring an extremum."""
    if len(profile) < 3:
        return {"status": "insufficient_samples", "support": 0.0, "tail_growth_ratio": None}
    growth = []
    for index in range(1, len(profile)):
        delta_x = abs(profile[index]["wavelength"] - profile[index - 1]["wavelength"])
        if delta_x > 0:
            growth.append((profile[index]["positive"] - profile[index - 1]["positive"]) / delta_x)
    if not growth:
        return {"status": "insufficient_samples", "support": 0.0, "tail_growth_ratio": None}
    maximum = max(growth)
    if maximum <= 0:
        return {"status": "no_positive_growth", "support": 0.0, "tail_growth_ratio": 0.0}
    tail = sorted(growth[-min(2, len(growth)):])
    tail_growth = tail[len(tail) // 2]
    ratio = max(0.0, tail_growth / maximum)
    positive = profile[-1]["positive"]
    negative = profile[-1]["negative"]
    overshoot_ratio = negative / positive if positive > 1e-15 else None
    support = max(0.0, min(1.0, 1 - ratio))
    if overshoot_ratio is not None:
        support *= max(0.0, 1 - min(1.0, overshoot_ratio))
    status = "converged" if ratio <= 0.1 else "approaching" if ratio <= 0.35 else "not_converged"
    return {"status": status, "support": support, "tail_growth_ratio": ratio,
            "max_growth": maximum, "tail_growth": tail_growth,
            "positive_area": positive, "negative_area": negative,
            "overshoot_ratio": overshoot_ratio, "growth_samples": len(growth)}


def area_support_for_interval(x, y, center, left, right):
    """Return left/right dynamic-CR area convergence for one endpoint pair."""
    center_index = nearest(x, center)
    left_index, right_index = nearest(x, left), nearest(x, right)
    if not left_index < center_index < right_index:
        return {"status": "invalid_center", "support": 0.0}
    left_profile = dynamic_area_profile(x, y, center, right, "L", left, center)
    right_profile = dynamic_area_profile(x, y, center, left, "R", center, right)
    left_metrics = area_convergence(left_profile)
    right_metrics = area_convergence(right_profile)
    full = area_between(x, y, left_index, right_index, left_index, right_index)
    return {"status": "ok", "support": (left_metrics["support"] + right_metrics["support"]) / 2,
            "left": left_metrics, "right": right_metrics, "signed_area": full["signed"],
            "positive_area": full["positive"], "negative_area": full["negative"]}

def first_plateau(profile, field="positive", tolerance=1e-12, sustained=2):
    """Return the first point after which area growth stays within tolerance."""
    if len(profile) < sustained + 1:
        return None
    for index in range(len(profile) - sustained):
        reference = profile[index][field]
        if all(abs(profile[index + offset][field] - reference) <= tolerance for offset in range(1, sustained + 1)):
            return {"wavelength": profile[index]["wavelength"], "index": profile[index]["index"], "area": reference}
    return None
