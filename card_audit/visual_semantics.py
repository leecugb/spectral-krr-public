#!/usr/bin/env python3
"""Visual-to-computational semantics for adjudicated spectral features.

This is a semantic adapter, not a new geometry algorithm. It never moves endpoints,
never infers a mineral, and never turns a disabled/unresolved feature into an absence.
"""
import math
import re
import statistics


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _geometry(feature, part=None):
    if part and isinstance(part.get("geometry"), dict):
        return part["geometry"]
    return feature.get("vector") or {}


def _flank_metrics(points, start, end, direction):
    samples = sorted((x, value) for x, value in points if start - 1e-12 <= x <= end + 1e-12)
    if len(samples) < 2:
        return {"sample_count": len(samples)}
    differences = [b[1] - a[1] for a, b in zip(samples, samples[1:])]
    slopes = [(b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(samples, samples[1:]) if b[0] > a[0]]
    area = sum(((1 - a[1]) + (1 - b[1])) / 2 * (b[0] - a[0]) for a, b in zip(samples, samples[1:]))
    return {
        "sample_count": len(samples), "cr_start": samples[0][1], "cr_end": samples[-1][1],
        "width": samples[-1][0] - samples[0][0],
        "mean_slope": (samples[-1][1] - samples[0][1]) / (samples[-1][0] - samples[0][0]),
        "extreme_slope": min(slopes) if direction == "descending_into_valley" else max(slopes),
        "cr_depth_area": area,
        "monotonic_fraction": sum(d <= 0 for d in differences) / len(differences) if direction == "descending_into_valley" else sum(d >= 0 for d in differences) / len(differences),
    }


def detect_saturation_transition(x, y):
    """Data-only three-segment change-point detection: baseline, steep edge, low tail.

    No source-stated onset or adjudicated endpoint is supplied to the detector.
    """
    points = sorted((a, b) for a, b in zip(x, y) if _number(a) and _number(b))
    if len(points) < 80:
        return None
    xs_all = [p[0] for p in points]
    span = xs_all[-1] - xs_all[0]
    lookback = min(0.6, max(0.25, 0.2 * span))
    work = [p for p in points if p[0] >= xs_all[-1] - lookback]
    if len(work) < 60:
        return None
    xs = [p[0] for p in work]
    raw = [p[1] for p in work]
    n = len(work)
    ys = [statistics.median(raw[max(0, i - 2):min(n, i + 3)]) for i in range(n)]
    sums = [[0.0] * (n + 1) for _ in range(5)]
    for i, (a, b) in enumerate(zip(xs, ys)):
        sums[0][i + 1] = sums[0][i] + a
        sums[1][i + 1] = sums[1][i] + b
        sums[2][i + 1] = sums[2][i] + a * a
        sums[3][i + 1] = sums[3][i] + a * b
        sums[4][i + 1] = sums[4][i] + b * b

    def fit(start, stop):
        count = stop - start
        sx = sums[0][stop] - sums[0][start]
        sy = sums[1][stop] - sums[1][start]
        sxx = sums[2][stop] - sums[2][start]
        sxy = sums[3][stop] - sums[3][start]
        syy = sums[4][stop] - sums[4][start]
        denominator = count * sxx - sx * sx
        slope = (count * sxy - sx * sy) / denominator if abs(denominator) > 1e-20 else 0.0
        intercept = (sy - slope * sx) / count
        sse = syy - 2 * intercept * sy - 2 * slope * sxy + intercept * intercept * count + 2 * intercept * slope * sx + slope * slope * sxx
        return slope, intercept, max(0.0, sse), sy / count

    best = None
    for i in range(20, n - 50):
        for j in range(i + 10, min(i + 60, n - 40) + 1):
            pre = fit(0, i)
            edge = fit(i, j)
            tail = fit(j, n)
            if edge[0] >= 0 or tail[3] >= 0.65 * pre[3]:
                continue
            if abs(edge[0]) < 2 * abs(tail[0]) or abs(edge[0]) < 1.5 * abs(pre[0]):
                continue
            score = pre[2] + edge[2] + tail[2]
            if best is None or score < best[0]:
                best = (score, i, j, pre, edge, tail)
    if best is None:
        return None
    score, i, j, pre, edge, tail = best
    return {"method": "three_segment_change_point_v1", "search_start": xs[0],
            "edge_start": xs[i], "onset": xs[j], "end": xs[-1], "score": score,
            "pre_segment": {"slope": pre[0], "mean": pre[3]}, "edge_segment": {"slope": edge[0], "mean": edge[3]},
            "tail_segment": {"slope": tail[0], "mean": tail[3]}}


def saturation_structure(feature, curve, edge_start):
    """Precursor descending edge followed by a relatively flat low-reflectance saturation region."""
    vector = feature.get("vector") or {}
    onset = feature.get("wavelength", vector.get("start"))
    end = vector.get("end")
    if not (_number(edge_start) and _number(onset) and _number(end) and edge_start < onset < end):
        raise ValueError("invalid saturation edge/onset/end")
    points = [(x, y) for x, y in zip(curve.get("x") or [], curve.get("y") or []) if _number(y)]

    def metrics(left, right):
        selected = [(x, y) for x, y in points if left <= x <= right]
        if len(selected) < 2:
            raise ValueError("insufficient saturation segment samples")
        xs = [p[0] for p in selected]
        ys = [p[1] for p in selected]
        differences = [b - a for a, b in zip(ys, ys[1:])]
        slopes = [(b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(selected, selected[1:]) if b[0] > a[0]]
        mean = statistics.mean(ys)
        std = statistics.pstdev(ys)
        return {"interval": [xs[0], xs[-1]], "start_value": ys[0], "end_value": ys[-1], "delta": ys[-1] - ys[0],
                "min": min(ys), "max": max(ys), "mean": mean, "std": std, "cv": std / mean if mean else None,
                "mean_slope": (ys[-1] - ys[0]) / (xs[-1] - xs[0]), "min_slope": min(slopes), "max_slope": max(slopes),
                "down_fraction": sum(d < 0 for d in differences) / len(differences),
                "up_fraction": sum(d > 0 for d in differences) / len(differences),
                "sample_count": len(selected)}

    region = metrics(onset, end)
    region["exact_zero_clipping"] = all(y == 0 for x, y in points if onset <= x <= end)
    return {"model": "descending_edge_then_low_reflectance_saturation", "onset": onset,
            "pre_saturation_edge": metrics(edge_start, onset), "saturated_absorption_region": region,
            "exact_flatness_required": False,
            "semantic": "steep descending edge followed by a relatively flat low-reflectance saturated absorption region"}


def single_band_structure(feature, part=None, geometry=None):
    """Valley center plus the two absorption flanks, with measured coherence evidence."""
    geometry = geometry if isinstance(geometry, dict) else _geometry(feature, part)
    left = (part or {}).get("left", geometry.get("full_left"))
    right = (part or {}).get("right", geometry.get("full_right"))
    cr_center = geometry.get("cr_band_pos", geometry.get("band_pos"))
    raw_center = geometry.get("raw_band_pos")
    resolved = all(_number(v) for v in (left, right, cr_center)) and left < cr_center < right
    structure = {
        "model": "valley_center_and_two_absorption_edges",
        "raw_valley_center": raw_center,
        "cr_valley_center": cr_center,
        "left_absorption_edge": {"interval": [left, cr_center], "direction": "descending_into_valley"} if resolved else None,
        "right_absorption_edge": {"interval": [cr_center, right], "direction": "ascending_from_valley"} if resolved else None,
        "resolved": resolved,
    }
    points = (part or {}).get("cr_points") or []
    if points and resolved:
        left_metrics = _flank_metrics(points, left, cr_center, "descending_into_valley")
        right_metrics = _flank_metrics(points, cr_center, right, "ascending_from_valley")
        structure["left_absorption_edge"].update(left_metrics)
        structure["right_absorption_edge"].update(right_metrics)
        structure["left_monotonic_fraction"] = left_metrics.get("monotonic_fraction")
        structure["right_monotonic_fraction"] = right_metrics.get("monotonic_fraction")
        if left_metrics.get("width") and right_metrics.get("width"):
            structure["width_asymmetry_ratio"] = left_metrics["width"] / right_metrics["width"]
        if left_metrics.get("cr_depth_area") is not None and right_metrics.get("cr_depth_area"):
            structure["area_asymmetry_ratio"] = left_metrics["cr_depth_area"] / right_metrics["cr_depth_area"]
        if left_metrics.get("cr_depth_area") is not None and right_metrics.get("cr_depth_area") is not None:
            structure["cr_depth_area_total"] = left_metrics["cr_depth_area"] + right_metrics["cr_depth_area"]
        left_mono = structure.get("left_monotonic_fraction")
        right_mono = structure.get("right_monotonic_fraction")
        if left_mono is not None and right_mono is not None:
            structure["flank_coherence"] = ("both_flanks_monotonic" if left_mono >= 0.9 and right_mono >= 0.9 else
                                             "left_flank_nonmonotonic" if left_mono < 0.9 <= right_mono else
                                             "right_flank_nonmonotonic" if right_mono < 0.9 <= left_mono else "both_flanks_nonmonotonic")
        if min(left_metrics.get("sample_count", 0), right_metrics.get("sample_count", 0)) < 3:
            structure["sampling_note"] = "limited_flank_sampling"
        if _number(raw_center) and _number(cr_center):
            structure["raw_cr_center_offset"] = abs(raw_center - cr_center)
    return structure


def composite_structure(feature, sample_features=None):
    """Describe component morphology; zero components means a plain interval region."""
    if not feature.get("component_uids"):
        return {"model": "interval_region", "morphology": "not_composite", "component_count": 0,
                "components": [], "main_components": [], "shoulder_components": [],
                "parent_scalar_rule": "no_independent_parent_band_depth"}
    by_uid = {item.get("uid"): item for item in (sample_features or [])}
    roles = feature.get("component_roles") or {}
    components = []
    for uid in feature.get("component_uids") or []:
        component = by_uid.get(uid, {})
        geometry = component.get("vector") or {}
        role = roles.get(uid, "component")
        shoulder = "shoulder" in role.lower()
        cr_center = geometry.get("cr_band_pos", geometry.get("band_pos"))
        components.append({
            "uid": uid, "role": role, "stated_center": component.get("wavelength"),
            "raw_minimum": geometry.get("raw_band_pos"), "cr_minimum": cr_center,
            "shoulder": shoulder,
            "independent_valley": (not shoulder and component.get("status") == "ok" and _number(cr_center)),
        })
    shoulders = [c for c in components if c["shoulder"]]
    independent = [c for c in components if not c["shoulder"]]
    if shoulders and len(independent) >= 2:
        morphology = "mixed_parallel_valleys_and_shoulder"
    elif shoulders:
        morphology = "shoulder_attached"
    elif len(independent) >= 2 and any(c["independent_valley"] for c in independent):
        morphology = "parallel_independent_valleys"
    else:
        morphology = "composite_unresolved"
    return {
        "model": "multi_feature_composite",
        "morphology": morphology,
        "component_count": len(components),
        "components": components,
        "main_components": [c["uid"] for c in independent if "main" in c["role"].lower()],
        "shoulder_components": [c["uid"] for c in shoulders],
        "parent_scalar_rule": "no_independent_parent_band_depth",
    }


def visual_computational_semantics(feature, part=None, sample_features=None):
    """Return the allowed visual/computational reading of one feature."""
    kind = feature.get("feature_type")
    status = feature.get("status")
    geometry = _geometry(feature, part)
    stated = feature.get("wavelength")
    available = feature.get("fingerprint_available") is not False
    scalar_authority = status in {"ok", "excluded_sample"} and available
    result = {
        "feature_type": kind,
        "status": status,
        "stated_center": stated,
        "scalar_authority": scalar_authority,
        "reference_only": status == "excluded_sample",
        "channels": ["raw"],
        "forbidden": [],
    }
    if kind == "band":
        raw_pos = geometry.get("raw_band_pos")
        cr_pos = geometry.get("cr_band_pos", geometry.get("band_pos"))
        result.update({
            "visual_object": "endpoint-bounded absorption valley",
            "continuum": "straight line between endpoint reflectances on the raw plot",
            "position": {"raw_minimum": raw_pos, "cr_minimum": cr_pos},
            "structure": single_band_structure(feature, part, geometry),
            "strength": {"cr_depth": geometry.get("cr_depth", geometry.get("depth")),
                         "raw_depth_endpoint_mean": geometry.get("raw_depth_endpoint_mean")},
            "channels": ["raw", "CR"],
            "allowed": ["report raw and CR positions separately", "compute depth only as 1-min(CR)"],
            "forbidden": ["treat vertical raw gap as depth", "require raw minimum to be interior when CR is coherent"],
        })
    elif kind == "peak":
        legacy = feature.get("vector") or {}
        has_cr_geometry = _number(geometry.get("cr_peak")) or geometry.get("geometry_model") == "endpoint_linear_continuum_cr_max"
        raw_prominence = None if has_cr_geometry else geometry.get("prominence")
        raw_prominence_source = None if has_cr_geometry else "legacy_vector"
        if has_cr_geometry and legacy and not _number(legacy.get("cr_peak")):
            raw_prominence = legacy.get("prominence")
            raw_prominence_source = "legacy_vector"
        if has_cr_geometry and raw_prominence is None:
            match = re.search(r"prominence\s*=\s*([-+0-9.eE]+)", feature.get("semantic") or "")
            if match:
                raw_prominence = float(match.group(1))
                raw_prominence_source = "semantic_text"
        raw_maximum = geometry.get("raw_peak_pos")
        if raw_maximum is None and not has_cr_geometry:
            raw_maximum = geometry.get("peak_pos")
        result.update({
            "visual_object": "endpoint-bounded reflectance peak",
            "continuum": "straight line between endpoint reflectances on the raw plot",
            "position": {"raw_maximum": raw_maximum, "cr_maximum": geometry.get("peak_pos") if has_cr_geometry else None},
            "interval": {"fingerprint": [(part or {}).get("left", geometry.get("full_left")), (part or {}).get("right", geometry.get("full_right"))],
                         "cr_half_height": [geometry.get("half_left"), geometry.get("half_right")] if has_cr_geometry else None,
                         "provisional": (part or {}).get("interval_provisional", False)},
            "strength": {"raw_prominence": raw_prominence, "raw_prominence_source": raw_prominence_source,
                         "cr_prominence": geometry.get("prominence") if has_cr_geometry else None, "endpoint_sensitive": True,
                         "cr_half_width": geometry.get("width") if has_cr_geometry else None, "legacy_raw_width": None if has_cr_geometry else geometry.get("width")},
            "channels": ["raw", "CR"] if has_cr_geometry else ["raw"],
            "allowed": ["compute CR prominence as max(CR)-1", "use CR half-height flanks for CR width", "label raw and CR prominence separately", "compare prominence only with its fingerprint interval and continuum"],
            "forbidden": ["call an upward peak an absorption depth", "use raw peak height as CR prominence", "treat half-height flanks as the full fingerprint interval", "apply a universal upper bound to endpoint-sensitive CR prominence"],
        })
    elif kind in {"edge", "transmission_edge"}:
        result.update({
            "visual_object": "monotonic transition interval",
            "position": {"stated_center": stated, "maximum_slope": geometry.get("max_slope_wavelength")},
            "strength": {"delta": geometry.get("delta"),
                         "delta_definition": geometry.get("side_window_definition", "legacy_unspecified_side_window"),
                         "side_window": geometry.get("side_window"), "left_window": geometry.get("left_window"), "right_window": geometry.get("right_window"),
                         "legacy_delta": (feature.get("vector") or {}).get("delta") if geometry is not (feature.get("vector") or {}) else None,
                         "max_slope": geometry.get("max_slope")},
            "allowed": ["describe direction and transition interval", "use side-window medians and slope", "record side-window bounds with every delta"],
            "forbidden": ["assign band depth to an edge", "treat the edge midpoint as a band minimum"],
        })
    elif kind == "saturation":
        result.update({
            "visual_object": "saturated absorption region with a precursor descending edge",
            "position": {"onset": stated, "affected_interval": [geometry.get("start"), geometry.get("end")]},
            "structure": (part or {}).get("saturation_structure"),
            "allowed": ["describe the preceding steep descending edge and subsequent relatively flat low-reflectance region", "retain measured fluctuations inside the saturated region"],
            "forbidden": ["require an exact zero or constant plateau", "compute band depth for the saturation region", "treat the onset alone as the whole affected interval"],
        })
    elif kind == "feature_region":
        result.update({
            "visual_object": "multi-feature composite region" if feature.get("component_uids") else "plain interval region",
            "position": {"interval": feature.get("interval"), "components": feature.get("component_uids") or []},
            "structure": composite_structure(feature, sample_features),
            "strength": {"slope": geometry.get("linear_slope", geometry.get("slope")), "cv": geometry.get("cv")},
            "allowed": ["describe the whole interval and component structure", "retain component-level evidence"],
            "forbidden": ["compute an independent parent-band depth", "erase shoulders because the parent is composite"],
        })
    elif kind == "ratio":
        parts = (feature.get("spectral_fingerprint") or {}).get("parts") or []
        component_uids = [p.get("source_uid") for p in parts if p.get("source_uid")]
        result.update({
            "visual_object": "derived relation between two component fingerprints",
            "position": {"pair": geometry.get("pair"), "component_uids": component_uids},
            "strength": {"ratio_measured": geometry.get("ratio_measured")},
            "allowed": ["keep the diagnosis on the ratio feature", "recompute from current component CR depths"],
            "forbidden": ["invent a third band from the ratio", "copy ratio-level provenance onto components"],
        })
    else:
        result.update({
            "visual_object": "raw interval evidence",
            "position": {"stated_center": stated},
            "allowed": ["retain raw position and morphology"],
            "forbidden": ["invent a normalized scalar without a type-specific definition"],
        })
    if not scalar_authority:
        result["scalar_note"] = "unresolved, disabled or reference-only; not an absence measurement"
    return result
