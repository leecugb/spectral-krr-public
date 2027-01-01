#!/usr/bin/env python3
"""Candidate endpoint recommendation and own-band CR acceptance.

Recommendations are decision support, not automatic scientific adjudication.
Human-reviewed endpoints and composite/shoulder semantics always take precedence.
"""
import math

import numpy as np

from B033_geometry import band_geometry, nearest
from area_endpoint_logic import area_between, area_support_for_interval
from cr_shape import cr_shape_metrics
from visual_valley import VisualValleyModel

_AREA_CACHE = {}
_AREA_INTEGRAL_CACHE = {}
_VISUAL_MODEL_CACHE = {}


def _cached_visual_model(x, y):
    key = (id(x), id(y))
    if key not in _VISUAL_MODEL_CACHE:
        _VISUAL_MODEL_CACHE[key] = (x, y, VisualValleyModel(x, y))
    return _VISUAL_MODEL_CACHE[key][2]


def _cached_area_integrals(x, y, left, right):
    key = (id(x), id(y), left, right)
    if key not in _AREA_INTEGRAL_CACHE:
        li, ri = nearest(x, left), nearest(x, right)
        try:
            result = area_between(x, y, li, ri, li, ri)
            result = {"status": "integrals_only", "support": None, "signed_area": result["signed"],
                      "positive_area": result["positive"], "negative_area": result["negative"]}
        except ValueError as exc:
            result = {"status": "error", "support": None, "error": str(exc)}
        _AREA_INTEGRAL_CACHE[key] = (x, y, result)
    return _AREA_INTEGRAL_CACHE[key][2]


def _cached_area_support(x, y, center, left, right):
    key = (id(x), id(y), center, left, right)
    if key not in _AREA_CACHE:
        try:
            result = area_support_for_interval(x, y, center, left, right)
        except ValueError as exc:
            result = {"status": "error", "support": 0.0, "error": str(exc)}
        _AREA_CACHE[key] = (x, y, result)
    return _AREA_CACHE[key][2]


def _is_shoulder_feature(feature):
    role = str(feature.get("role") or "").strip().lower()
    if role:
        return role == "shoulder"
    notes = {str(note).strip().lower() for note in (feature.get("shape_notes") or [])}
    semantic = " ".join(str(feature.get(field) or "") for field in ("semantic", "expert_semantic")).lower()
    before_shoulder = semantic.split("shoulder", 1)[0]
    main_band_with_shoulder = " with " in before_shoulder and ("absorption" in before_shoulder or "band" in before_shoulder)
    if main_band_with_shoulder:
        return False
    return "shoulder" in notes or "shoulder" in semantic


def evaluate_band_endpoints(feature, other_features, left, right, x, y, center_tolerance=0.02):
    """Evaluate an independent band interval without banning spectral overlap."""
    issues = []
    center = feature.get("wavelength")
    if not isinstance(center, (int, float)) or not left < center < right:
        issues.append("quoted center is outside endpoints")
    try:
        vector = band_geometry(x, y, center, left, right)
    except (ValueError, TypeError) as exc:
        return None, [str(exc)]
    if vector["depth"] <= 1e-12 or vector["cr_depth"] <= 1e-12:
        issues.append("non-positive CR band depth")
    if vector.get("cr_at_endpoint"):
        issues.append("CR minimum is at an endpoint")
    own_error = abs(vector["cr_band_pos"] - center)
    if own_error > center_tolerance:
        issues.append("CR minimum does not resolve the stated band center")
    nearest_other = min(
        (abs(vector["cr_band_pos"] - other["wavelength"]) for other in other_features
         if other.get("uid") != feature.get("uid") and other.get("feature_type") == "band"
         and isinstance(other.get("wavelength"), (int, float))),
        default=None,
    )
    if nearest_other is not None and nearest_other <= center_tolerance and nearest_other < own_error:
        issues.append("CR minimum is closer to a neighboring stated band")
    return vector, issues


def _curvature_indices(x, y, sigma):
    """Include raw/smoothed wing inflections without using them as ranking weights."""
    smoothed = _smooth(y, sigma) if sigma else list(y)
    if len(smoothed) < 5:
        return set()
    first = np.gradient(smoothed, x)
    second = np.gradient(first, x)
    changes = np.where(second[:-1] * second[1:] < 0)[0] + 1
    margin = max(2, int(2 * sigma))
    return {int(index) for index in changes if margin <= index < len(smoothed) - margin}


def _search_indices(indices, x, y, broad_search, search_points):
    """Return bounded endpoint candidates, adding multiscale raw peaks for broad searches."""
    if not broad_search or len(indices) <= search_points:
        return indices
    step = max(1, (len(indices) + search_points - 1) // search_points)
    selected = set(indices[::step]) | {indices[0], indices[-1]}
    index_set = set(indices)
    for sigma in (0, 1, 2, 4):
        smoothed = _smooth(y, sigma) if sigma else list(y)
        selected |= index_set & _local_maxima(smoothed)
        selected |= index_set & _curvature_indices(x, y, sigma)
    return sorted(selected)


def recommend_band_intervals(feature, other_features, x, y, center_tolerance=0.02,
                             max_half_width=0.12, limit=3, area_weight=0.0, require_v=True,
                             require_visual=False, visual_min_support=0.15, visual_exponent=1.0,
                             visual_min_center_support=None, broad_search=False, search_points=64):
    """Recommend own-band intervals using CR morphology and optional visual evidence.

    Independent bands require V-shaped CR by default. Clear raw valleys may use
    multiscale peak evidence to reorder area candidates; weak evidence falls back
    to CR+area. Shoulders are defined by CR peak-valley morphology, never by a
    mandatory raw minimum. Growth convergence and overshoot are diagnostics.
    The search is bounded by the nearest stated band center when one is nearby.
    Candidates containing another stated center are excluded only from this
    independent-band recommender; coupled bands may still be adjudicated manually.
    """
    center = feature.get("wavelength")
    if require_visual and not require_v:
        raise ValueError("visual independent-band recommendation requires require_v=True")
    center_min_support = visual_min_support if visual_min_center_support is None else visual_min_center_support
    if not 0 <= visual_min_support <= 1 or not 0 <= center_min_support <= 1 or visual_exponent < 0:
        raise ValueError("invalid visual support threshold or exponent")
    if search_points < 8:
        raise ValueError("search_points must be at least 8")
    if feature.get("feature_type") != "band" or feature.get("status") != "ok" or not isinstance(center, (int, float)):
        return []
    if len(x) != len(y) or len(x) < 5 or any(not x[i] < x[i + 1] for i in range(len(x) - 1)):
        raise ValueError("endpoint recommendation requires a strictly increasing matched spectrum")
    center_index = nearest(x, center)
    steps = [x[i + 1] - x[i] for i in range(max(0, center_index - 20), min(len(x) - 1, center_index + 20))]
    local_step = sorted(steps)[len(steps) // 2] if steps else max_half_width / 20
    other_centers = [other["wavelength"] for other in other_features
                     if other.get("uid") != feature.get("uid") and other.get("feature_type") == "band"
                     and isinstance(other.get("wavelength"), (int, float))]
    nearest_distance = min((abs(other - center) for other in other_centers), default=max_half_width)
    half_span = min(max_half_width, nearest_distance) if nearest_distance else max_half_width
    half_span = max(half_span, 4 * local_step)
    if require_visual:
        left_distance = min((center - other for other in other_centers if other < center), default=max_half_width)
        right_distance = min((other - center for other in other_centers if other > center), default=max_half_width)
        left_span = max(min(max_half_width, left_distance), 4 * local_step)
        right_span = max(min(max_half_width, right_distance), 4 * local_step)
    else:
        left_span = right_span = half_span
    left_indices = _search_indices([i for i in range(0, center_index) if x[i] >= center - left_span], x, y, broad_search, search_points)
    right_indices = _search_indices([i for i in range(center_index + 1, len(x)) if x[i] <= center + right_span], x, y, broad_search, search_points)
    minimum_index_span = 3 if require_visual else 4
    candidates = []
    for li in left_indices:
        for ri in right_indices:
            if ri - li < minimum_index_span:
                continue
            left, right = x[li], x[ri]
            if not left < center < right:
                continue
            if any(left <= other <= right for other in other_centers):
                continue
            vector, issues = evaluate_band_endpoints(feature, other_features, left, right, x, y, center_tolerance)
            if issues:
                continue
            width = vector["width"]
            # A weak width penalty avoids both neighbor-band windows and the
            # opposite failure: tiny minimum-centered clips that remove wings.
            morphology_quality = vector["depth"] / (width ** 0.1)
            center_penalty = 2 * abs(vector["cr_band_pos"] - center) / center_tolerance
            area = {"status": "not_computed", "support": 0.0}
            score = morphology_quality - center_penalty
            candidates.append({
                "left": left, "right": right, "score": score,
                "morphology_quality": morphology_quality, "area": area, "vector": vector,
                "recommendation": "candidate_only_requires_expert_review",
            })
    for item in candidates:
        item["shape"] = cr_shape_metrics(x, y, item["left"], item["right"], adaptive_noise=require_visual)
    if require_v:
        # V is a hard representation gate, not a soft ranking preference.
        candidates = [item for item in candidates if item["shape"]["shape"] == "V"]
    elif candidates:
        maximum_depth = max(item["vector"]["depth"] for item in candidates)
        candidates = [item for item in candidates if item["vector"]["depth"] >= 0.2 * maximum_depth]
    if require_visual:
        model = _cached_visual_model(x, y)
        shoulder_feature = _is_shoulder_feature(feature)
        for item in candidates:
            item["visual"] = model.interval_metrics(center, item["left"], item["right"], weak_threshold=center_min_support)
            item["visual"]["representation"] = "shoulder" if shoulder_feature else item["visual"]["morphology"]
            item["visual"]["center_condition"] = "CR_valley" if shoulder_feature else "raw_valley_plus_CR_valley"
        center_candidates = [item for item in candidates
                             if shoulder_feature or item["visual"]["center_support"] >= center_min_support]
        if shoulder_feature:
            # Shoulder existence is a CR peak-valley decision, never a raw-minimum gate.
            selected = center_candidates
            channel = "CR_shoulder"
        else:
            selected = [item for item in center_candidates
                        if item["visual"]["peak_boundary_support"] >= visual_min_support]
            channel = "peak"
            if not selected:
                # Weak valleys on a sloping continuum keep their CR candidates;
                # raw inflection evidence remains diagnostic rather than a hard gate.
                selected = center_candidates
                channel = "CR_area_fallback"
        for item in selected:
            evidence_channel = "peak" if channel == "peak" else "inflection"
            item["visual"]["ranking_boundary_support"] = item["visual"].get(evidence_channel + "_boundary_support", 0.0)
            item["visual"]["ranking_boundary_channel"] = channel
        candidates = selected
    for item in candidates:
        item["area"] = (_cached_area_integrals(x, y, item["left"], item["right"])
                        if require_v and area_weight == 0 else
                        _cached_area_support(x, y, center, item["left"], item["right"]))
        if require_v:
            signed_area = item["area"].get("signed_area")
            if signed_area is None or (require_visual and signed_area <= 0):
                item["score"] = -math.inf
                continue
            # Visual mode ranks area only after raw valley/boundary acceptance.
            item["score"] = signed_area
            if require_visual:
                # Peak support ranks alternatives. Inflection evidence is diagnostic
                # only; shoulder/fallback channels use pure area to avoid tiny clips.
                exponent = visual_exponent if item["visual"]["ranking_boundary_channel"] == "peak" else 0.0
                item["score"] *= item["visual"]["ranking_boundary_support"] ** exponent
            if area_weight:
                item["score"] *= 1 + area_weight * item["area"]["support"]
            item["objective"] = "maximize_visual_supported_signed_CR_area" if require_visual else "maximize_signed_CR_area_within_V"
        else:
            item["score"] += area_weight * item["area"]["support"]
    candidates = [item for item in candidates if math.isfinite(item["score"])]
    candidates.sort(key=lambda item: (-item["score"], item["vector"]["width"], item["left"], item["right"]))
    candidates = candidates[:limit]
    if require_v and area_weight == 0:
        # Full expansion profiles are diagnostics; only the returned leaders need them.
        for item in candidates[:3]:
            item["area"] = _cached_area_support(x, y, center, item["left"], item["right"])
    return candidates


def _smooth(values, sigma):
    radius = max(1, int(3 * sigma))
    kernel = [math.exp(-0.5 * (i / sigma) ** 2) for i in range(-radius, radius + 1)]
    total = sum(kernel)
    kernel = [value / total for value in kernel]
    padded = [values[0]] * radius + list(values) + [values[-1]] * radius
    return [sum(padded[i + offset] * weight for offset, weight in enumerate(kernel)) for i in range(len(values))]


def _local_maxima(values):
    return {i for i in range(1, len(values) - 1) if values[i] > values[i - 1] and values[i] >= values[i + 1]}


def separation_boundary_support(x, y):
    """Return multiscale separating-peak support for every sample index."""
    maxima = [(_local_maxima(_smooth(y, sigma)), weight) for sigma, weight in ((1.0, 1.0), (2.0, 0.75))]
    support = []
    for index in range(len(x)):
        value = 0.0
        for indices, weight in maxima:
            if not indices:
                continue
            distance = min(abs(index - other) for other in indices)
            value = max(value, weight / (1 + distance))
        support.append(value)
    return support


def _joint_candidates(left_uid, right_uid, left_candidates, right_candidates, x, support):
    right_by_left = {}
    for candidate in right_candidates:
        right_by_left.setdefault(candidate["left"], []).append(candidate)
    joint = []
    for left in left_candidates:
        for right in right_by_left.get(left["right"], []):
            boundary_index = nearest(x, left["right"])
            boundary_support = support[boundary_index]
            score = left["score"] + right["score"] + 0.12 * boundary_support
            confidence = "high" if boundary_support >= 0.65 else "medium" if boundary_support >= 0.3 else "low"
            joint.append({"left_uid": left_uid, "right_uid": right_uid, "boundary": left["right"],
                          "left_interval": [left["left"], left["right"]], "right_interval": [right["left"], right["right"]],
                          "boundary_support": boundary_support, "confidence": confidence, "score": score,
                          "left_vector": left["vector"], "right_vector": right["vector"]})
    joint.sort(key=lambda item: (-item["score"], -item["boundary_support"], item["boundary"]))
    distinct = []
    seen = set()
    for item in joint:
        if item["boundary"] in seen:
            continue
        seen.add(item["boundary"])
        distinct.append(item)
        if len(distinct) == 3:
            break
    return distinct


def recommend_sample_endpoints(features, x, y, center_tolerance=0.02, max_half_width=0.12, area_weight=0.0, pool_size=100, require_v=True,
                               require_visual=False, visual_min_support=0.15, visual_exponent=1.0,
                               visual_min_center_support=None, broad_search=False, search_points=64):
    """Recommend independent candidates and flag possible inseparable composites."""
    bands = [feature for feature in features
             if feature.get("feature_type") == "band" and feature.get("status") == "ok"
             and isinstance(feature.get("wavelength"), (int, float))]
    visual_model = _cached_visual_model(x, y) if require_visual else None
    center_min_support = visual_min_support if visual_min_center_support is None else visual_min_center_support
    result = {}
    for feature in bands:
        candidates = recommend_band_intervals(feature, bands, x, y, center_tolerance, max_half_width, limit=pool_size,
                                              area_weight=area_weight, require_v=require_v, require_visual=require_visual,
                                              visual_min_support=visual_min_support, visual_exponent=visual_exponent,
                                              visual_min_center_support=center_min_support, broad_search=broad_search, search_points=search_points)
        visual_center = visual_model.center_metrics(feature["wavelength"]) if visual_model else None
        shoulder_feature = _is_shoulder_feature(feature)
        if visual_center:
            visual_center["condition"] = "CR_valley" if shoulder_feature else "raw_valley_plus_CR_valley"
        if candidates:
            recommendation = "review_candidates"
        elif visual_center and shoulder_feature:
            recommendation = "review_shoulder_CR_or_boundary"
        elif visual_center and visual_center["support"] < center_min_support:
            recommendation = "review_shoulder_or_unresolved"
        elif visual_center:
            recommendation = "review_weak_valley_or_missing_boundary"
        else:
            recommendation = "review_composite_or_unresolved"
        result[feature["uid"]] = {
            "candidates": candidates,
            "possible_composite_with": [],
            "visual_center": visual_center,
            "recommendation": recommendation,
        }
    joint_by_uid = {feature["uid"]: [] for feature in bands}
    ordered = sorted(bands, key=lambda feature: feature["wavelength"])
    if len(ordered) > 1:
        support = separation_boundary_support(x, y)
        for left_feature, right_feature in zip(ordered, ordered[1:]):
            if right_feature["wavelength"] - left_feature["wavelength"] > 0.15:
                continue
            joint = _joint_candidates(left_feature["uid"], right_feature["uid"], result[left_feature["uid"]]["candidates"], result[right_feature["uid"]]["candidates"], x, support)
            joint_by_uid[left_feature["uid"]].extend(joint)
            joint_by_uid[right_feature["uid"]].extend(joint)
    for uid, joint in joint_by_uid.items():
        result[uid]["joint_candidates"] = sorted(joint, key=lambda item: (-item["score"], item["boundary"]))[:3]
    for index, feature in enumerate(bands):
        for other in bands[index + 1:]:
            if abs(feature["wavelength"] - other["wavelength"]) > center_tolerance:
                continue
            uid, other_uid = feature["uid"], other["uid"]
            if result[uid]["candidates"] and result[other_uid]["candidates"]:
                continue
            pair_distance = abs(feature["wavelength"] - other["wavelength"])
            pair_center = (feature["wavelength"] + other["wavelength"]) / 2
            padding = max(0.02, 2 * pair_distance)
            try:
                shared = band_geometry(x, y, pair_center, pair_center - padding, pair_center + padding)
            except ValueError:
                continue
            if shared["depth"] <= 0 or shared["cr_at_endpoint"]:
                continue
            evidence = {"left": shared["full_left"], "right": shared["full_right"], "cr_band_pos": shared["cr_band_pos"], "depth": shared["depth"]}
            for first, second in ((uid, other_uid), (other_uid, uid)):
                if second not in result[first]["possible_composite_with"]:
                    result[first]["possible_composite_with"].append(second)
                result[first]["shared_composite_evidence"] = evidence
                result[first]["recommendation"] = "review_composite_representation"
    for item in result.values():
        item["possible_composite_with"].sort()
        item["candidates"] = item["candidates"][:3]
    return result


def recommend_sample_dual_endpoints(features, x, y, center_tolerance=0.02, max_half_width=0.12,
                                    pool_size=100, visual_min_support=0.25, visual_exponent=0.5,
                                    visual_min_center_support=0.15, endpoint_tolerance=0.0011,
                                    broad_search=False, search_points=64):
    """Return area-primary and visual-alternative evidence without auto-adjudication."""
    area = recommend_sample_endpoints(features, x, y, center_tolerance, max_half_width,
                                      pool_size=pool_size, require_visual=False, broad_search=broad_search, search_points=search_points)
    visual = recommend_sample_endpoints(features, x, y, center_tolerance, max_half_width,
                                        pool_size=pool_size, require_visual=True,
                                        visual_min_support=visual_min_support, visual_exponent=visual_exponent,
                                        visual_min_center_support=visual_min_center_support,
                                        broad_search=broad_search, search_points=search_points)
    result = {}
    for uid in area:
        area_candidates = area[uid]["candidates"]
        visual_candidates = visual[uid]["candidates"]
        area_best = area_candidates[0] if area_candidates else None
        visual_best = visual_candidates[0] if visual_candidates else None
        same_top = bool(area_best and visual_best
                        and abs(area_best["left"] - visual_best["left"]) <= endpoint_tolerance
                        and abs(area_best["right"] - visual_best["right"]) <= endpoint_tolerance)
        if same_top:
            status = "consensus"
        elif area_best and visual_best:
            status = "disagreement"
        elif visual_best:
            status = "visual_only"
        elif area_best:
            status = "area_only"
        else:
            status = "unresolved"
        union = []
        seen = set()
        for evidence, candidates in (("area", area_candidates), ("visual", visual_candidates)):
            for rank, candidate in enumerate(candidates, 1):
                key = (candidate["left"], candidate["right"])
                if key not in seen:
                    seen.add(key)
                    union.append({"left": candidate["left"], "right": candidate["right"], "evidence": []})
                entry = next(item for item in union if (item["left"], item["right"]) == key)
                entry["evidence"].append({"method": evidence, "rank": rank, "score": candidate["score"]})
        result[uid] = {"status": status, "auto_apply": False,
                       "primary": area_best or visual_best,
                       "area_candidates": area_candidates, "visual_candidates": visual_candidates,
                       "candidate_union": union, "visual_center": visual[uid].get("visual_center"),
                       "area_joint_candidates": area[uid].get("joint_candidates", []),
                       "visual_joint_candidates": visual[uid].get("joint_candidates", []),
                       "possible_composite_with": sorted(set(area[uid]["possible_composite_with"] + visual[uid]["possible_composite_with"]))}
    return result
