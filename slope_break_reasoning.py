#!/usr/bin/env python3
"""Raw-wing slope-break geometry as direct B evidence of band superposition.

The expert relation supplies the breakpoint and mechanism scope.  This module
computes multi-window raw flank slopes, excludes parent-main contamination and
keeps local CR extrema secondary.  It never assigns a mineral or crystallinity.
"""
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))
import analyze as A

PROFILE = "raw_slope_break_absorption_superposition_v1"
EXECUTION_TYPE = "raw_slope_break_absorption_superposition"
DEFAULT_FLANK_WINDOWS = (0.005, 0.01, 0.015, 0.02, 0.025, 0.03)


def _fit(points):
    if len(points) < 4:
        return None
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    denominator = sum((value - mean_x) ** 2 for value in xs)
    if denominator <= 0:
        return None
    slope = sum((x - mean_x) * (y - mean_y) for x, y in points) / denominator
    intercept = mean_y - slope * mean_x
    residuals = [y - (slope * x + intercept) for x, y in points]
    return {
        "slope_per_um": slope,
        "intercept": intercept,
        "residual_rms": math.sqrt(sum(value ** 2 for value in residuals) / len(residuals)),
        "point_count": len(points),
    }


def _window(relation, x, y, breakpoint, width):
    epsilon = 1e-9
    left = [(a, b) for a, b in zip(x, y) if breakpoint - width - epsilon <= a <= breakpoint + epsilon]
    right = [(a, b) for a, b in zip(x, y) if breakpoint - epsilon <= a <= breakpoint + width + epsilon]
    parent = relation.get("parent_center_um")
    parent_contamination = False
    if isinstance(parent, (int, float)) and math.isfinite(parent):
        if parent > breakpoint:
            parent_contamination = any(a >= parent for a, _ in right)
        elif parent < breakpoint:
            parent_contamination = any(a <= parent for a, _ in left)
    interval = [(a, b) for a, b in zip(x, y) if breakpoint - width - epsilon <= a <= breakpoint + width + epsilon]
    values = [b for _, b in interval]
    direction = relation.get("raw_wing_direction", "falling")
    monotonic = all(values[i + 1] <= values[i] for i in range(len(values) - 1)) if direction == "falling" else all(values[i + 1] >= values[i] for i in range(len(values) - 1))
    left_fit, right_fit = _fit(left), _fit(right)
    row = {
        "half_flank_window_um": width,
        "left": left_fit, "right": right_fit,
        "parent_main_contamination": parent_contamination,
        "raw_monotonic_across_flanks": monotonic,
        "raw_wing_direction": direction,
        "slope_change_right_minus_left_per_um2": None,
        "slope_ratio_right_over_left": None,
        "abs_slope_ratio_right_over_left": None,
        "direction_matched": False,
        "state": "unresolved",
        "statistical_significance_test_performed": False,
        "shoulder_depth_metric_used": False,
    }
    if left_fit is None or right_fit is None:
        row["state"] = "insufficient_flank_points"
        return row
    left_slope, right_slope = left_fit["slope_per_um"], right_fit["slope_per_um"]
    row.update({
        "slope_change_right_minus_left_per_um2": right_slope - left_slope,
        "slope_ratio_right_over_left": right_slope / left_slope if left_slope else None,
        "abs_slope_ratio_right_over_left": abs(right_slope) / abs(left_slope) if left_slope else None,
    })
    wing_signs_valid = (left_slope < 0 and right_slope < 0) if direction == "falling" else (left_slope > 0 and right_slope > 0)
    expected = relation.get("expected_slope_change", "right_abs_slope_increase")
    if expected == "right_abs_slope_increase":
        direction_matched = wing_signs_valid and abs(right_slope) > abs(left_slope)
    elif expected == "right_abs_slope_decrease":
        direction_matched = wing_signs_valid and abs(right_slope) < abs(left_slope)
    elif expected == "any_slope_change":
        direction_matched = wing_signs_valid and right_slope != left_slope
    else:
        row["state"] = "invalid_expected_slope_change"
        return row
    row["direction_matched"] = direction_matched
    if parent_contamination:
        row["state"] = "parent_main_contamination"
    elif not monotonic:
        row["state"] = "raw_monotonicity_violated"
    elif not direction_matched:
        row["state"] = "slope_direction_not_matched"
    else:
        row["state"] = "qualified"
    return row


def _unresolved(relation, state, reason):
    return {
        "state": state, "reason": reason, "records": [],
        "slope_break_relation": relation,
        "H_state": "not_independently_evaluated",
        "mechanism_evaluated": False,
        "physical_absence_proven": False,
        "mineral_identity_proven": False,
    }


def evaluate_feature(sample, feature, curves):
    relation = feature.get("slope_break_relation")
    if not isinstance(relation, dict):
        return _unresolved(None, "slope_break_unresolved_relation_missing", "slope_break_relation_missing")
    breakpoint = relation.get("breakpoint_um")
    if not isinstance(breakpoint, (int, float)) or isinstance(breakpoint, bool) or not math.isfinite(breakpoint):
        return _unresolved(relation, "slope_break_unresolved_breakpoint_missing", "finite_breakpoint_required")
    if relation.get("shoulder_uid") != feature.get("uid"):
        return _unresolved(relation, "slope_break_unresolved_relation_invalid", "shoulder_uid_mismatch")
    features = {item["uid"]: item for item in sample.get("features") or []}
    parent_uid = relation.get("parent_uid")
    if parent_uid and parent_uid not in features:
        return _unresolved(relation, "slope_break_unresolved_relation_invalid", "parent_uid_not_found")
    parts = (feature.get("spectral_fingerprint") or {}).get("parts") or []
    if not parts:
        return _unresolved(relation, "slope_break_unresolved_fingerprint_missing", "recorded_fingerprint_required")
    source_record = (feature.get("source") or {}).get("record")
    records = []
    for part in parts:
        candidates = [(record, raw) for record, raw in curves.items() if not part.get("sensor") or raw.get("sensor") == part["sensor"]]
        selected = None
        if source_record and any(record == source_record for record, _ in candidates):
            selected = next((record, raw) for record, raw in candidates if record == source_record)
        elif len(candidates) == 1:
            selected = candidates[0]
        if selected is None:
            records.append({
                "record": source_record, "sensor": part.get("sensor"),
                "status": "geometry_unresolved_ambiguous_record", "observation_qualified": False,
            })
            continue
        record, raw = selected
        x, y, input_qa = A.clean_with_qa(raw["x"], raw["y"])
        base = {
            "record": record, "sensor": raw.get("sensor"), "measurement": raw.get("measurement"),
            "input_qa": input_qa, "breakpoint_um": breakpoint,
            "parent_uid": parent_uid, "parent_center_um": relation.get("parent_center_um"),
            "observation_qualified": False,
        }
        left, right = part.get("left"), part.get("right")
        tolerance = 1e-6
        if not isinstance(left, (int, float)) or not isinstance(right, (int, float)) or left >= right or not left - tolerance <= breakpoint <= right + tolerance:
            records.append(dict(base, status="slope_break_outside_recorded_fingerprint", diagnostic_availability="not_applicable_malformed_relation"))
            continue
        segment = A.contiguous_segment(input_qa, left, right, tolerance=tolerance)
        if segment is None:
            availability = "not_testable_no_spectrum_coverage" if not x or x[0] > left or x[-1] < right else "not_testable_channel_gap" if input_qa.get("channel_gap_count") else "not_testable_contiguous_interval"
            records.append(dict(base, status=availability, diagnostic_availability=availability))
            continue
        windows = relation.get("flank_windows_um") or list(DEFAULT_FLANK_WINDOWS)
        rows = [_window(relation, x, y, breakpoint, float(width)) for width in windows]
        qualified = [row for row in rows if row["state"] == "qualified"]
        minimum = relation.get("min_qualified_windows", 2)
        representative_window = relation.get("representative_flank_window_um", 0.01)
        representative = next((row for row in qualified if row["half_flank_window_um"] == representative_window), qualified[0] if qualified else None)
        cr_declared = relation.get("local_cr_morphology_extremum_um")
        cr_stored = (feature.get("vector") or {}).get("cr_band_pos")
        cr_consistent = None
        if cr_declared is not None and cr_stored is not None:
            cr_consistent = abs(cr_declared - cr_stored) <= relation.get("cr_extremum_tolerance_um", 0.02)
        observation_qualified = len(qualified) >= minimum and representative is not None
        base.update({
            "status": "ok" if observation_qualified else "slope_break_unresolved_no_qualified_flank_series",
            "observation_qualified": observation_qualified,
            "contiguous_segment": segment,
            "flank_windows": rows,
            "qualified_window_count": len(qualified),
            "minimum_qualified_windows": minimum,
            "representative_flank_window_um": representative["half_flank_window_um"] if representative else None,
            "representative_geometry": representative,
            "local_cr_morphology_extremum_um": cr_declared,
            "local_cr_extremum_consistent_with_stored_secondary_geometry": cr_consistent,
            "local_CR_extremum_is_breakpoint": False,
            "shoulder_depth_used_as_primary_evidence": False,
            "superposition_evidence_role": "direct_raw_spectral_morphology_of_absorption_band_superposition",
            "superposition_morphology_supported": observation_qualified,
            "physical_absence_proven": False,
        })
        records.append(base)
    available = [row for row in records if row.get("observation_qualified")]
    representative = available[0] if available else None
    vector = None
    if representative:
        vector = {
            "method": "raw_slope_break",
            "geometry_profile": PROFILE,
            "breakpoint_um": breakpoint,
            "parent_uid": parent_uid,
            "parent_center_um": relation.get("parent_center_um"),
            "representative_flank_window_um": representative["representative_flank_window_um"],
            "left_slope_per_um": representative["representative_geometry"]["left"]["slope_per_um"],
            "right_slope_per_um": representative["representative_geometry"]["right"]["slope_per_um"],
            "slope_change_right_minus_left_per_um2": representative["representative_geometry"]["slope_change_right_minus_left_per_um2"],
            "abs_slope_ratio_right_over_left": representative["representative_geometry"]["abs_slope_ratio_right_over_left"],
            "qualified_window_count": representative["qualified_window_count"],
            "local_cr_morphology_extremum_um": relation.get("local_cr_morphology_extremum_um"),
            "superposition_evidence_role": "direct_raw_spectral_morphology_of_absorption_band_superposition",
        }
    return {
        "state": "slope_break_superposition_observation_available_for_review" if available else "slope_break_superposition_unresolved_no_qualified_record",
        "records": records,
        "slope_break_relation": relation,
        "representative_vector": vector,
        "absorption_superposition_morphology_supported": bool(available),
        "superposition_evidence_role": "direct_raw_spectral_morphology_of_absorption_band_superposition",
        "parent_component_relation_implied": False,
        "independent_evidence_count_increment": 0,
        "shoulder_depth_used_as_primary_evidence": False,
        "absolute_weakening_proven": False,
        "crystallinity_evaluated": False,
        "mineral_identity_proven": False,
        "H_state": "not_independently_evaluated",
        "mechanism_evaluated": False,
        "mechanism_links_evaluated": False,
        "physical_absence_proven": False,
        "writeback_eligible": False,
    }
