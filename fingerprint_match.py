#!/usr/bin/env python3
"""Stored spectral-fingerprint interval matching and same-record grouping.

The evaluator crops a target spectrum to each stored fingerprint interval,
removes the continuum, resamples the stored fingerprint to the target axis and
applies the existing CRAMM feature evaluator. A fingerprint is accepted only
when explicit constraints are declared and satisfied. Results are candidate B
states, not mineral identities or independently validated classifications.
"""
import hashlib
import html
import json
import re
from pathlib import Path

import numpy as np

import cramm_rule_fit as CRF
import analyze as A
import fingerprint_knowledge_graph as FKG

SCHEMA = "fingerprint-match-evaluation/1.1"
EXECUTION_TYPE = "fingerprint_match"
ROW_RE = re.compile(r'<tr data-fk="(?P<uid>F\d+)".*?</tr>', re.S)
PRE_RE = re.compile(r'<pre class="fingerprint-json" data-uid="[^"]+">(.*?)</pre>', re.S)


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _unavailable(uid, status, reason):
    return {
        "uid": uid,
        "status": status or "unavailable",
        "reason": reason or "fingerprint_unavailable",
        "points": [],
    }


def canonical_sensor(value):
    """Normalise spelling only; never merge distinct instrument families."""
    if not isinstance(value, str) or not value.strip():
        return None
    return re.sub(r"[\s_\-]+", "", value).upper()


def _reject_duplicate_part_hashes(parts):
    """Fail closed on an exact stored duplicate instead of counting it twice.

    ``part_hash_validated`` reports only whether the part payload matches its
    stored sha256; it does not assert uniqueness or eligibility for matching.
    Consumers checking eligibility must use ``part_integrity_accepted`` (and
    ``part_hash_unique``) alongside ``status``. Duplicate rows therefore carry
    ``part_hash_validated=True`` (hash chain verified) together with
    ``status='integrity_error'``, ``part_hash_unique=False`` and
    ``part_integrity_accepted=False``.
    """
    output = []
    seen = {}
    for index, part in enumerate(parts):
        part_hash = part.get("part_sha256")
        if part.get("status") == "recorded" and part_hash and part_hash in seen:
            row = dict(
                _unavailable(part["uid"], "integrity_error", "duplicate_fingerprint_part_sha256"),
                part_sha256=part_hash,
                part_hash_validated=part.get("part_hash_validated", True),
                part_hash_unique=False,
                part_integrity_accepted=False,
                duplicate_of_part_index=seen[part_hash],
                part_hash_validated_scope="payload_hash_matches_stored_value_only_not_uniqueness_or_eligibility",
            )
            output.append(row)
            continue
        if part.get("status") == "recorded" and part_hash:
            seen[part_hash] = index
            part = dict(part, part_hash_unique=True, part_integrity_accepted=True)
        output.append(part)
    return output


def _normalise_part(uid, part, source_card, source_card_sha256):
    """Convert one stored part and verify its content hash when supplied."""
    stored_hash = part.get("sha256")
    if not stored_hash:
        return _unavailable(uid, "integrity_error", "fingerprint_part_sha256_missing")
    hash_validated = None
    if stored_hash:
        payload = {key: value for key, value in part.items() if key != "sha256"}
        actual = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
        hash_validated = actual == stored_hash
        if not hash_validated:
            return _unavailable(uid, "integrity_error", "fingerprint_part_sha256_mismatch")
    try:
        points = part.get("points") or []
        x = np.asarray([float(point[0]) for point in points], dtype=float)
        y = np.asarray([float(point[1]) for point in points], dtype=float)
        finite = np.isfinite(x) & np.isfinite(y)
        x, y = x[finite], y[finite]
        if x.size > 1 and np.any(np.diff(x) <= 0):
            return _unavailable(uid, "invalid_fingerprint", "fingerprint_axis_not_strictly_increasing")
        left, right = float(part["left"]), float(part["right"])
        if not np.isfinite(left) or not np.isfinite(right) or left >= right:
            raise ValueError("invalid fingerprint interval")
    except (KeyError, TypeError, ValueError, IndexError) as error:
        return _unavailable(uid, "invalid_fingerprint", str(error))
    return {
        "uid": uid,
        "status": "recorded",
        "reason": None,
        "role": part.get("role") or "interval",
        "source_uid": part.get("source_uid"),
        "source_card": str(source_card) if source_card is not None else None,
        "source_card_sha256": source_card_sha256,
        "source_card_sha256_scope": "historical_pre_fingerprint_embedding_snapshot_not_current_card_integrity",
        "sensor": part.get("sensor"),
        "curve": part.get("curve"),
        "endpoint_source": part.get("endpoint_source"),
        "left": left,
        "right": right,
        "x": x,
        "y": y,
        "part_sha256": stored_hash,
        "part_hash_validated": hash_validated,
        "constraints": part.get("constraints"),
    }


def feature_fingerprints(feature, source_card=None):
    """Read only the addressed feature's stored fingerprint, never the whole card."""
    uid = feature["uid"]
    payload = feature.get("spectral_fingerprint") or {}
    status = payload.get("status")
    if status != "recorded":
        return [_unavailable(uid, status, payload.get("reason"))]
    return _reject_duplicate_part_hashes([
        _normalise_part(uid, part, source_card, payload.get("source_card_sha256"))
        for part in payload.get("parts") or []
    ])


def load_fingerprints(card_path):
    """Read stored interval fingerprints from one parse-card HTML file."""
    card_path = Path(card_path)
    text = card_path.read_text(encoding="utf-8")
    output = []
    for row_match in ROW_RE.finditer(text):
        uid = row_match.group("uid")
        for pre_match in PRE_RE.finditer(row_match.group(0)):
            payload = json.loads(html.unescape(pre_match.group(1)))
            status = payload.get("status")
            if status != "recorded":
                output.append(_unavailable(uid, status, payload.get("reason")))
                continue
            parts = [
                _normalise_part(
                    uid, part, card_path, payload.get("source_card_sha256"),
                )
                for part in payload.get("parts") or []
            ]
            output.extend(_reject_duplicate_part_hashes(parts))
    return output


def resample_fingerprint(part, target_x, fwhm_um=None):
    """Resample stored points to the target wavelength axis."""
    x, y = np.asarray(part["x"], dtype=float), np.asarray(part["y"], dtype=float)
    if x.size < 2 or np.ptp(x) <= 0:
        return np.full(target_x.shape, np.nan), "invalid_fingerprint_axis"
    if fwhm_um is not None:
        return CRF.resample_gaussian(x, y, target_x, np.full(target_x.shape, fwhm_um)), "gaussian_fwhm"
    return np.interp(target_x, x, y, left=np.nan, right=np.nan), "linear_interp"


def _finite_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and np.isfinite(value)
    )


def constraint_validation_error(constraints):
    """Return a stable error code for malformed or internally inconsistent rules."""
    if constraints is None:
        return None
    if not isinstance(constraints, dict):
        return "invalid_constraints"
    if "raw_level_scale_comparable" in constraints and not isinstance(constraints["raw_level_scale_comparable"], bool):
        return "invalid_raw_level_scale_comparable"
    fit = constraints.get("fit_constraint")
    if fit is not None and not _finite_number(fit):
        return "invalid_fit_constraint"
    depth = constraints.get("depth_constraints")
    if depth is not None:
        if not isinstance(depth, (list, tuple)) or len(depth) != 2:
            return "invalid_depth_constraints"
        if any(value is not None and not _finite_number(value) for value in depth):
            return "invalid_depth_constraints"
        if all(value is not None for value in depth) and depth[0] > depth[1]:
            return "invalid_depth_constraint_order"
    continuum = constraints.get("continuum_constraints")
    continuum_keys = {
        "left_min", "left_max", "mean_min", "mean_max",
        "right_min", "right_max", "ratio_min", "ratio_max",
    }
    if continuum is not None:
        if not isinstance(continuum, dict) or set(continuum) - continuum_keys:
            return "invalid_continuum_constraints"
        if any(value is not None and not _finite_number(value) for value in continuum.values()):
            return "invalid_continuum_constraints"
        for lower, upper in (("left_min", "left_max"), ("mean_min", "mean_max"),
                             ("right_min", "right_max"), ("ratio_min", "ratio_max")):
            if continuum.get(lower) is not None and continuum.get(upper) is not None:
                if continuum[lower] > continuum[upper]:
                    return "invalid_continuum_constraint_order"
    residual_limit = constraints.get("residual_max_abs")
    if residual_limit is not None and (
        not _finite_number(residual_limit) or residual_limit < 0
    ):
        return "invalid_residual_max_abs"
    raw = constraints.get("raw_slope_constraints")
    if raw is not None:
        if not isinstance(raw, dict):
            return "invalid_raw_slope_constraints"
        expected = raw.get("expected_direction", "match_reference")
        if expected not in {"falling", "rising", "match_reference", "any"}:
            return "invalid_raw_slope_direction"
        tolerance = raw.get("tolerance_per_um")
        if tolerance is not None and (not _finite_number(tolerance) or tolerance < 0):
            return "invalid_raw_slope_tolerance"
        minimum, maximum = raw.get("min_slope_per_um"), raw.get("max_slope_per_um")
        if any(value is not None and not _finite_number(value) for value in (minimum, maximum)):
            return "invalid_raw_slope_bounds"
        if minimum is not None and maximum is not None and minimum > maximum:
            return "invalid_raw_slope_bound_order"
    return None


def constraints_declared(constraints):
    """Require valid quantitative acceptance; direction/residual alone insufficient.

    Declaration requires at least one positive ``fit_constraint``, a positive
    bound in ``depth_constraints`` (so ``[0, None]`` alone does not declare), or a
    non-zero value in ``continuum_constraints``. ``raw_slope_constraints``
    (including direction-only) and ``residual_max_abs`` are treated only as
    additional vetoes on top of declared quantitative acceptance: without a
    fit/depth/continuum anchor, residual-only or slope-only bounds can accept
    near-zero-depth noise and therefore return ``constraints_not_declared``.
    """
    if constraint_validation_error(constraints) is not None or not isinstance(constraints, dict):
        return False
    fit = constraints.get("fit_constraint")
    if _finite_number(fit) and fit > 0:
        return True
    depth = constraints.get("depth_constraints") or []
    if len(depth) == 2 and any(
        _finite_number(value) and value > 0 for value in depth
    ):
        return True
    continuum = constraints.get("continuum_constraints") or {}
    return any(
        _finite_number(value) and value != 0 for value in continuum.values()
    )


def _raw_endpoint_geometry(x, y, left, right):
    """Linearly interpolate the two exact endpoints; never average half bands."""
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    if x.size < 2 or np.any(np.diff(x) <= 0) or not left < right:
        return {
            "continuum_left_reflectance": None,
            "continuum_right_reflectance": None,
            "raw_continuum_slope_per_um": None,
        }
    left_y = float(np.interp(left, x, y, left=np.nan, right=np.nan))
    right_y = float(np.interp(right, x, y, left=np.nan, right=np.nan))
    slope = (right_y - left_y) / (right - left) if np.isfinite(left_y) and np.isfinite(right_y) else None
    return {
        "continuum_left_reflectance": left_y if np.isfinite(left_y) else None,
        "continuum_right_reflectance": right_y if np.isfinite(right_y) else None,
        "raw_continuum_slope_per_um": slope,
        "raw_endpoint_method": "linear_interpolated_exact_endpoints_v1",
        "raw_endpoint_positions": [left, right],
    }


def _raw_slope_guard(part, target_x, target_y, left, right, constraints, measurement=None, raw_level_scale_comparable=False):
    """Apply declared raw-direction and slope vetoes before any CR fitting.

    Never raises on malformed ``raw_slope_constraints``: invalid direct input
    returns ``raw_slope_guard_status='invalid_constraints'`` with a stable
    ``raw_slope_error`` code and ``raw_slope_compatible=False`` (fail closed).
    """
    reference = _raw_endpoint_geometry(part["x"], part["y"], left, right)
    target = _raw_endpoint_geometry(target_x, target_y, left, right)
    output = dict(target)
    output["reference_raw_continuum_slope_per_um"] = reference["raw_continuum_slope_per_um"]
    if constraints is not None and not isinstance(constraints, dict):
        return dict(
            output, raw_slope_guard_status="invalid_constraints",
            raw_slope_compatible=False, raw_slope_error="invalid_constraints",
        )
    rule = (constraints or {}).get("raw_slope_constraints")
    if rule:
        error_code = constraint_validation_error({"raw_slope_constraints": rule})
        if error_code is not None:
            return dict(
                output, raw_slope_guard_status="invalid_constraints",
                raw_slope_compatible=False, raw_slope_error=error_code,
            )
    if not rule:
        return dict(output, raw_slope_guard_status="not_applicable", raw_slope_compatible=None)
    scale_required = any(rule.get(key) is not None for key in ("tolerance_per_um", "min_slope_per_um", "max_slope_per_um"))
    if scale_required and measurement != "AREF" and raw_level_scale_comparable is not True:
        return dict(
            output, raw_slope_guard_status="evidence_missing", raw_slope_compatible=False,
            raw_slope_error="raw_slope_scale_not_comparable", measurement=measurement,
            raw_level_scale_comparable=False,
        )
    target_slope = target["raw_continuum_slope_per_um"]
    reference_slope = reference["raw_continuum_slope_per_um"]
    if target_slope is None or reference_slope is None:
        return dict(output, raw_slope_guard_status="evidence_missing", raw_slope_compatible=False)
    expected = rule.get("expected_direction", "match_reference")
    tolerance = rule.get("tolerance_per_um")
    if expected == "match_reference":
        if tolerance is not None:
            compatible = abs(target_slope - reference_slope) <= tolerance
        elif reference_slope == 0:
            return dict(
                output,
                raw_slope_guard_status="evidence_missing",
                raw_slope_compatible=False,
                raw_slope_expected_direction=expected,
                raw_slope_tolerance_per_um=tolerance,
            )
        else:
            compatible = target_slope * reference_slope >= 0
    elif expected == "rising":
        compatible = target_slope > 0
    elif expected == "falling":
        compatible = target_slope < 0
    elif expected == "any":
        compatible = True
    else:
        return dict(
            output, raw_slope_guard_status="invalid_constraints",
            raw_slope_compatible=False, raw_slope_error="invalid_raw_slope_direction",
        )
    minimum, maximum = rule.get("min_slope_per_um"), rule.get("max_slope_per_um")
    if minimum is not None:
        compatible = compatible and target_slope >= minimum
    if maximum is not None:
        compatible = compatible and target_slope <= maximum
    return dict(
        output,
        raw_slope_guard_status="satisfied" if compatible else "violated",
        raw_slope_compatible=compatible,
        raw_slope_expected_direction=expected,
        raw_slope_tolerance_per_um=tolerance,
    )


def _invalid_target_record(uid, target_record, target_raw, left, right, error):
    sensor = target_raw.get("sensor") if isinstance(target_raw, dict) else None
    return {
        "uid": uid,
        "record": target_record,
        "sensor": sensor,
        "fingerprint_left": left,
        "fingerprint_right": right,
        "state": "evidence_missing",
        "reason": "invalid_target_record",
        "target_record_valid": False,
        "target_record_error": str(error),
        "accepted": False,
        "physical_absence_proven": False,
        "instrument_kernel_validated": False,
    }


def _clean_target_axis(target_raw):
    """Validate and clean one target record, raising ValueError on bad input."""
    if not isinstance(target_raw, dict):
        raise ValueError(f"target record must be a mapping, got {type(target_raw).__name__}")
    if "x" not in target_raw or "y" not in target_raw:
        missing = [key for key in ("x", "y") if key not in target_raw]
        raise ValueError(f"target record missing required keys: {missing}")
    raw_x, raw_y = target_raw["x"], target_raw["y"]
    if isinstance(raw_x, (str, bytes)) or isinstance(raw_y, (str, bytes)):
        raise ValueError("target x/y must be numeric sequences, not strings")
    target_x, target_y, input_qa = A.clean_with_qa(raw_x, raw_y)
    return np.asarray(target_x, dtype=float), np.asarray(target_y, dtype=float), input_qa


def evaluate_fingerprint_part(part, target_record, target_raw, fwhm_um=None, constraints=None):
    """Evaluate one stored fingerprint interval on one target record.

    Malformed target records (missing x/y, length mismatch, non-numeric values or
    non-mapping input) return an explicit per-record ``evidence_missing`` result
    with ``reason='invalid_target_record'`` rather than raising, so one bad
    record never aborts other records of the same fingerprint.
    """
    left, right = part.get("left"), part.get("right")
    uid = part.get("uid")
    try:
        target_x, target_y, input_qa = _clean_target_axis(target_raw)
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        return _invalid_target_record(uid, target_record, target_raw, left, right, error)
    return _evaluate_prepared(part, target_record, target_raw, (target_x, target_y, input_qa),
                              fwhm_um=fwhm_um, constraints=constraints)


class TargetMatcher:
    """Clean one target once when checking many stored intervals."""

    def __init__(self, record, raw):
        self.record = record
        self.raw = {"sensor": raw.get("sensor"), "measurement": raw.get("measurement")}
        self.axis = _clean_target_axis(raw)

    def evaluate(self, part, constraints=None, fwhm_um=None):
        return _evaluate_prepared(part, self.record, self.raw, self.axis, fwhm_um, constraints)


def _evaluate_prepared(part, target_record, target_raw, axis, fwhm_um, constraints):
    left, right = part["left"], part["right"]
    uid = part.get("uid")
    target_x, target_y, input_qa = axis
    axis_tolerance = max(1e-9, 1e-6 * max(1.0, abs(left), abs(right)))
    mask = (target_x >= left - axis_tolerance) & (target_x <= right + axis_tolerance)
    constraints = part.get("constraints") if constraints is None else constraints
    base = {
        "uid": uid,
        "record": target_record,
        "sensor": target_raw.get("sensor"),
        "measurement": target_raw.get("measurement"),
        "input_qa": input_qa,
        "fingerprint_left": left,
        "fingerprint_right": right,
        "endpoint_axis_tolerance_um": axis_tolerance,
        "target_point_count": int(mask.sum()),
        "target_record_valid": True,
        "accepted": False,
        "physical_absence_proven": False,
        "instrument_kernel_validated": False,
    }
    segment = A.contiguous_segment(input_qa, left, right, tolerance=axis_tolerance)
    if segment is None:
        if not target_x.size or target_x[0] > left or target_x[-1] < right:
            availability = "not_testable_no_spectrum_coverage"
        elif input_qa.get("channel_gap_count"):
            availability = "not_testable_channel_gap"
        else:
            availability = "not_testable_contiguous_interval"
        return dict(
            base, state="evidence_missing_coverage", reason=availability,
            diagnostic_availability=availability, contiguous_segment=None,
        )
    base["contiguous_segment"] = segment
    if mask.sum() < 3:
        return dict(base, state="evidence_missing_coverage", reason="insufficient_target_coverage")
    constraint_error = constraint_validation_error(constraints)
    if constraint_error is not None:
        return dict(
            base,
            state="evidence_missing",
            reason=constraint_error,
            constraint_state="invalid_constraints",
            resampling_mode="not_run_with_invalid_constraints",
            fwhm_um=fwhm_um,
        )
    if not constraints_declared(constraints):
        return dict(
            base,
            state="evidence_missing",
            reason="constraints_not_declared",
            constraint_state="evidence_missing_constraints",
            resampling_mode="not_run_without_constraints",
            fwhm_um=fwhm_um,
        )
    reference, mode = resample_fingerprint(part, target_x, fwhm_um)
    if mode == "linear_interp" and len(part["x"]):
        near_left = (target_x < part["x"][0]) & (target_x >= part["x"][0] - axis_tolerance)
        near_right = (target_x > part["x"][-1]) & (target_x <= part["x"][-1] + axis_tolerance)
        reference[near_left] = part["y"][0]
        reference[near_right] = part["y"][-1]
    valid = mask & np.isfinite(reference) & np.isfinite(target_y)
    if valid.sum() < 3:
        return dict(base, state="evidence_missing_coverage", reason="no_finite_resampled_points")
    evaluation_x = target_x[valid].copy()
    evaluation_x[np.abs(evaluation_x - left) <= axis_tolerance] = left
    evaluation_x[np.abs(evaluation_x - right) <= axis_tolerance] = right
    effective_left, effective_right = float(evaluation_x[0]), float(evaluation_x[-1])
    base["effective_continuum_endpoints"] = [effective_left, effective_right]
    base["continuum_window_method"] = "actual_target_extreme_samples_within_declared_interval_v1"
    feature = {
        "continuum_endpoints": [effective_left, effective_left, effective_right, effective_right],
        "continuum_constraints": (constraints or {}).get("continuum_constraints"),
        "fit_constraint": (constraints or {}).get("fit_constraint"),
        "depth_constraints": (constraints or {}).get("depth_constraints"),
        "residual_max_abs": (constraints or {}).get("residual_max_abs"),
        "feature_weight": 1.0,
    }
    raw_guard = _raw_slope_guard(
        part, evaluation_x, target_y[valid], effective_left, effective_right, constraints,
        measurement=target_raw.get("measurement"),
        raw_level_scale_comparable=(constraints or {}).get("raw_level_scale_comparable") is True,
    )
    if raw_guard["raw_slope_guard_status"] == "invalid_constraints":
        return dict(
            base, **raw_guard, state="evidence_missing",
            reason=raw_guard.get("raw_slope_error", "invalid_raw_slope_constraints"),
            constraint_state="invalid_constraints",
        )
    if raw_guard["raw_slope_guard_status"] == "evidence_missing":
        return dict(base, **raw_guard, state="evidence_missing", reason="raw_slope_evidence_missing")
    if raw_guard["raw_slope_guard_status"] == "violated":
        return dict(base, **raw_guard, state="not_observed_on_qualified_record", reason="raw_slope_constraint")
    continuum_rule = (constraints or {}).get("continuum_constraints") or {}
    if (
        any(value is not None for value in continuum_rule.values())
        and target_raw.get("measurement") != "AREF"
        and (constraints or {}).get("raw_level_scale_comparable") is not True
    ):
        return dict(
            base, **raw_guard, state="evidence_missing", reason="raw_continuum_scale_not_comparable",
            diagnostic_availability="not_testable_raw_reflectance_scale",
            raw_level_scale_comparable=False,
        )
    result = CRF.evaluate_feature(target_y[valid], reference[valid], evaluation_x, feature)
    accepted = bool(result.get("accepted"))
    if accepted:
        state = "fingerprint_present_on_qualified_record"
    elif result.get("reason") == "invalid_or_singular_continuum":
        state = "evidence_missing"
    else:
        state = "not_observed_on_qualified_record"
    return dict(
        base,
        **raw_guard,
        state=state,
        accepted=accepted,
        reason=result.get("reason"),
        r2=result.get("r2"),
        depth=result.get("depth"),
        k0=result.get("k0"),
        k1=result.get("k1"),
        residual_max_abs=result.get("residual_max_abs"),
        residual_rms=result.get("residual_rms"),
        residual_degrees_of_freedom=result.get("residual_degrees_of_freedom"),
        low_dof_review_required=result.get("low_dof_review_required"),
        target_valid_point_count=int(valid.sum()),
        fit_constraint=feature["fit_constraint"],
        depth_constraints=feature["depth_constraints"],
        residual_max_abs_constraint=feature["residual_max_abs"],
        constraint_state="declared",
        continuum_endpoints=[effective_left, effective_right],
        continuum_fit_method="CRF_upper_continuum_v1",
        continuum_constraint_window_method="exact_endpoint_samples_v1",
        resampling_mode=mode,
        fwhm_um=fwhm_um,
    )


def _missing_part_record(part, record=None, reason="no_target_record_with_matching_sensor"):
    state = (
        "evidence_missing_sensor_mismatch"
        if reason in {"no_target_record_with_matching_sensor", "fingerprint_sensor_missing"}
        else "evidence_missing_coverage"
    )
    return {
        "record": record,
        "sensor": part.get("sensor"),
        "state": state,
        "accepted": False,
        "reason": reason,
        "physical_absence_proven": False,
    }


def evaluate_feature(sample, feature, repository, fwhm_um=None, constraints=None, curves=None):
    """Evaluate one ``(entry, uid)`` fingerprint and its same-record part groups."""
    entry, uid = sample["entry"], feature["uid"]
    resolved = repository.curves(entry)
    source_card = Path(repository.cards_dir) / resolved["card"]
    fingerprints = feature_fingerprints(feature, source_card)
    curves = resolved["curves"] if curves is None else curves
    evaluations = []
    for part_index, part in enumerate(fingerprints):
        if part["status"] != "recorded":
            evaluations.append({
                "uid": uid,
                "part_index": part_index,
                "state": "evidence_missing",
                "accepted": False,
                "reason": part["reason"],
                "part_sha256": part.get("part_sha256"),
                "part_hash_validated": part.get("part_hash_validated"),
                "part_hash_unique": part.get("part_hash_unique"),
                "part_integrity_accepted": False,
                "duplicate_of_part_index": part.get("duplicate_of_part_index"),
                "physical_absence_proven": False,
            })
            continue
        expected_sensor = canonical_sensor(part.get("sensor"))
        records = [
            evaluate_fingerprint_part(part, record, raw, fwhm_um, constraints)
            for record, raw in sorted(curves.items())
            if expected_sensor is not None and canonical_sensor(raw.get("sensor")) == expected_sensor
        ]
        if not records:
            reason = "fingerprint_sensor_missing" if expected_sensor is None else "no_target_record_with_matching_sensor"
            missing = _missing_part_record(part, reason=reason)
            missing["available_target_sensors"] = sorted({
                raw.get("sensor") for raw in curves.values() if raw.get("sensor") is not None
            })
            records = [missing]
        evaluations.append({
            "uid": uid,
            "part_index": part_index,
            "role": part.get("role"),
            "source_uid": part.get("source_uid"),
            "sensor": part.get("sensor"),
            "left": part["left"],
            "right": part["right"],
            "source_card_sha256": part["source_card_sha256"],
            "source_card_sha256_scope": part["source_card_sha256_scope"],
            "part_sha256": part.get("part_sha256"),
            "part_hash_validated": part.get("part_hash_validated"),
            "part_hash_unique": part.get("part_hash_unique"),
            "part_integrity_accepted": part.get("part_integrity_accepted", True),
            "records": records,
        })

    target_records = sorted({
        record["record"] for item in evaluations for record in item.get("records", [])
        if record.get("record") is not None
    })
    record_groups = []
    for record in target_records:
        results = []
        for item in evaluations:
            match = next((row for row in item.get("records", []) if row.get("record") == record), None)
            if match is None:
                match = _missing_part_record(item, record, "required_part_not_available_on_record")
            results.append(dict(match, part_index=item["part_index"], role=item.get("role")))
        accepted = bool(results) and all(row.get("accepted") for row in results)
        if accepted:
            state = "fingerprint_present_on_qualified_record"
            reason = "all_required_parts_accepted_on_same_record"
        elif any(row.get("state") in {
            "evidence_missing", "evidence_missing_coverage", "evidence_missing_sensor_mismatch",
        } for row in results):
            state = "evidence_missing"
            reason = "required_part_coverage_constraints_or_geometry_missing"
        elif any(row.get("state") == "not_observed_on_qualified_record" for row in results):
            state = "not_observed_on_qualified_record"
            reason = "one_or_more_required_parts_failed_declared_constraints"
        else:
            state = "evidence_missing"
            reason = "required_part_state_unresolved"
        record_groups.append({
            "record": record,
            "sensor": next((row.get("sensor") for row in results if row.get("sensor")), None),
            "state": state,
            "accepted": accepted,
            "reason": reason,
            "required_part_count": len(results),
            "accepted_part_count": sum(bool(row.get("accepted")) for row in results),
            "parts": results,
            "physical_absence_proven": False,
        })

    accepted_records = sorted({row["record"] for row in record_groups if row["accepted"]})
    if accepted_records:
        state = "fingerprint_present_on_qualified_record"
    elif any(row["state"] == "not_observed_on_qualified_record" for row in record_groups):
        state = "not_observed_on_qualified_record"
    elif evaluations:
        state = "evidence_missing"
    else:
        state = "evidence_missing_no_stored_fingerprints"
    accepted_part_record_pair_count = sum(
        bool(record.get("accepted"))
        for item in evaluations for record in item.get("records", [])
    )
    target_record_errors = [
        {
            "part_index": item["part_index"],
            "record": row.get("record"),
            "reason": row.get("reason"),
            "error": row.get("target_record_error"),
        }
        for item in evaluations for row in item.get("records", [])
        if row.get("reason") == "invalid_target_record"
    ]
    return {
        "schema": SCHEMA,
        "identity": {"entry": entry, "uid": uid},
        "state": state,
        "records": evaluations,
        "record_groups": record_groups,
        "target_record_errors": target_record_errors,
        "target_record_error_count": len(target_record_errors),
        "accepted_records": accepted_records,
        "accepted_record_count": len(accepted_records),
        "accepted_part_record_pair_count": accepted_part_record_pair_count,
        "accepted_fingerprint_record_pair_count": accepted_part_record_pair_count,
        "pair_count_semantics": "accepted_part_record_pairs_not_unique_fingerprints_or_records",
        "fingerprint_part_count": len(evaluations),
        "source_card": str(source_card),
        "source_card_sha256_scope": "historical_pre_fingerprint_embedding_snapshot_not_current_card_integrity",
        "source_basis": resolved.get("source_basis", "card_spectrum_candidate_reanalysis"),
        "record_provenance": resolved.get("record_provenance", {}),
        "fwhm_um": fwhm_um,
        "constraints_declared": any(
            constraints_declared(constraints if constraints is not None else part.get("constraints"))
            for part in fingerprints if part.get("status") == "recorded"
        ),
        "instrument_kernel_validated": False,
        "H_state": "not_independently_evaluated",
        "knowledge_context": FKG.feature_context(sample, feature),
        "mechanism_evaluated": False,
        "physical_absence_proven": False,
        "writeback_eligible": False,
    }


def presence_observation(result):
    """Adapt one fingerprint part or same-record group to diagnostic vocabulary."""
    import diagnostic_decision as DD
    state = result.get("state")
    detail = {
        "coverage": state not in {"evidence_missing", "evidence_missing_coverage"},
        "measured_state": state,
        "accepted": result.get("accepted", False),
        "r2": result.get("r2"),
        "depth": result.get("depth"),
        "record": result.get("record"),
        "sensor": result.get("sensor"),
        "reason": result.get("reason"),
        "accepted_part_count": result.get("accepted_part_count"),
        "required_part_count": result.get("required_part_count"),
    }
    if state == "fingerprint_present_on_qualified_record":
        return DD.observation("satisfied", **detail)
    if state == "not_observed_on_qualified_record":
        return DD.observation("violated", **detail)
    return DD.observation("evidence_missing", **detail)


def observations_by_record(result):
    """Expose one feature's observations for the combination-reasoning layer."""
    return {row["record"]: presence_observation(row) for row in result.get("record_groups", [])}
