#!/usr/bin/env python3
"""Neutral evidence-gating helpers for knowledge-guided spectral interpretation.

The functions in this module preserve the legacy maximum-depth result while
adding a quality-filtered result. They do not estimate mineral-identification
accuracy and never turn a dual-window hit into a structural identification.
"""
import math
from numbers import Real

EVIDENCE_CONCLUSIONS = (
    "not_supported_by_current_data",
    "weak_present",
    "present",
)


def _finite_depth(value):
    if isinstance(value, bool):
        raise ValueError("a boolean is not a curve depth")
    try:
        depth = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"invalid curve depth: {value!r}") from error
    if not math.isfinite(depth):
        raise ValueError(f"non-finite curve depth cannot be graded: {value!r}")
    return depth


def _validate_thresholds(weak, strong):
    if (not isinstance(weak, Real) or not isinstance(strong, Real)
            or isinstance(weak, bool) or isinstance(strong, bool)
            or not (0 < weak < strong < math.inf)):
        raise ValueError("depth thresholds must be finite with 0 < weak < strong")


def _grade(depth, weak_threshold, strong_threshold):
    if depth >= strong_threshold:
        return 2
    if depth >= weak_threshold:
        return 1
    return 0


def depth_grade(depth, weak_threshold=0.003, strong_threshold=0.02):
    """Map a finite depth to the project's three evidence grades (0/1/2)."""
    _validate_thresholds(weak_threshold, strong_threshold)
    return _grade(_finite_depth(depth), weak_threshold, strong_threshold)


def summarize_curve_evidence(curves, weak_threshold=0.003, strong_threshold=0.02, decouple_negative=False):
    """Compare legacy and quality-filtered aggregation on the same records.

    Each curve needs a finite ``depth`` and ``status``; non-finite depths raise
    ``ValueError`` rather than silently grading NaN as 0 or corrupting ``max``.
    ``band_pos`` is retained by the caller, not used here. The legacy result
    takes the maximum over all curves; the filtered result admits only records
    whose final status is ``ok``. ``all_curves_grade`` is the strictest
    cross-curve summary: non-ok records count as grade zero. No accuracy claim
    is attached to either result.

    Shared-floor limitation (audit D3): when callers set ``depth_floor`` at
    least ``weak_threshold`` (0.003 by default), every ``status == "ok"`` record
    has ``depth >= 0.003`` and therefore ``filtered_grade >= 1``, making the
    legacy ``not_observed_on_qualified_record`` branch effectively unreachable
    on engine-produced records.

    ``filtered_state`` distinguishes an empty qualified-record set from a
    qualified negative measurement. With ``decouple_negative=True`` (model
    ``decoupled_geometry_and_position_v1``), if no record has status ``ok`` and
    EVERY record is a usable non-detection (``status == "noise_level"``,
    ``geometry_status_before_noise == "ok"`` and ``position_compatible``
    true), the state is ``not_observed_on_decoupled_non_detection`` with
    ``qualified_negative=True`` (model-scoped, never physical-absence proof).
    Decoupled non-detections are not ok-qualified records and are not a generic
    DD contradiction. Geometry and position gates are never bypassed. The
    legacy conclusion remains unchanged in both modes.
    """
    _validate_thresholds(weak_threshold, strong_threshold)
    if not isinstance(decouple_negative, bool):
        raise ValueError("decouple_negative must be a boolean")
    curves = list(curves)
    if not curves:
        raise ValueError("at least one curve is required")
    depths = [_finite_depth(curve["depth"]) for curve in curves]
    dominant_index = max(range(len(curves)), key=depths.__getitem__)
    dominant = curves[dominant_index]
    raw_depth = depths[dominant_index]
    accepted_depths = [depth for curve, depth in zip(curves, depths) if curve.get("status") == "ok"]
    filtered_depth = max(accepted_depths, default=0.0)
    raw_grade = _grade(raw_depth, weak_threshold, strong_threshold)
    filtered_grade = _grade(filtered_depth, weak_threshold, strong_threshold)
    non_detection = [
        curve for curve in curves
        if curve.get("status") == "noise_level"
        and curve.get("position_compatible") is True
        and curve.get("geometry_status_before_noise") == "ok"
    ]
    qualified_negative = bool(accepted_depths) and filtered_grade == 0
    if decouple_negative and not accepted_depths and non_detection and len(non_detection) == len(curves):
        filtered_state = "not_observed_on_decoupled_non_detection"
        qualified_negative = True
    elif not accepted_depths:
        filtered_state = "unresolved_no_qualified_record"
    elif filtered_grade == 0:
        filtered_state = "not_observed_on_qualified_record"
    elif filtered_grade == 1:
        filtered_state = "weak_support_on_qualified_record"
    else:
        filtered_state = "support_on_qualified_record"
    all_curves_grade = (
        _grade(min(depths), weak_threshold, strong_threshold)
        if len(accepted_depths) == len(curves) else 0
    )
    return {
        "raw_depth": raw_depth,
        "raw_grade": raw_grade,
        "raw_conclusion": EVIDENCE_CONCLUSIONS[raw_grade],
        "filtered_depth": filtered_depth,
        "filtered_grade": filtered_grade,
        "filtered_conclusion": EVIDENCE_CONCLUSIONS[filtered_grade],
        "filtered_state": filtered_state,
        "qualified_negative": qualified_negative,
        "negative_evidence_model": "decoupled_geometry_and_position_v1" if decouple_negative else "legacy_ok_only_v1",
        "non_detection_usable_count": len(non_detection),
        "all_curves_grade": all_curves_grade,
        "curve_count": len(curves),
        "ok_count": len(accepted_depths),
        "changed": raw_grade != filtered_grade,
        "dominant_status": dominant.get("status"),
    }


def mica_window_hits(positions):
    """Retain both AlOH and MgOH window hits without priority-based erasure."""
    positions = [float(value) for value in positions]
    aloh = any(2.18 < value < 2.24 for value in positions)
    mgoh = any(2.28 < value < 2.42 for value in positions)
    candidates = []
    if aloh:
        candidates.append("dioctahedral_AlOH")
    if mgoh:
        candidates.append("trioctahedral_MgOH")
    return {
        "aloh": aloh,
        "mgoh": mgoh,
        "both": aloh and mgoh,
        "candidates": candidates,
        "review_required": aloh and mgoh,
        "note": "dual hits expose competing interpretations; they do not prove mixed structure",
    }
