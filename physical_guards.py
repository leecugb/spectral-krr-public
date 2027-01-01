#!/usr/bin/env python3
"""Literature-grounded measurement and diagnostic-scope guards.

Thresholds supplied by callers are rule-specific working parameters, never
universal constants.  Missing provenance stays evidence_missing and atmospheric
or instrumental non-testability is never converted into physical absence.
"""
import math

EARTH_REMOTE = {"earth_atmosphere_remote", "airborne_earth", "spacecraft_earth"}
AIRLESS = {"airless_body_spacecraft", "laboratory", "lab"}


def _numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def atmospheric_correction_validation(wavelength, metadata):
    """Validate correction provenance and a real mask before window use."""
    metadata = metadata or {}
    correction = metadata.get("atmospheric_correction")
    mask = metadata.get("atmospheric_transmittance_mask")
    missing = []
    invalid = []
    if not isinstance(correction, dict):
        missing.append("structured_atmospheric_correction")
    else:
        if not correction.get("method") or not correction.get("source"):
            missing.append("atmospheric_correction_method_and_source")
        if correction.get("applied_to_record") is not True:
            missing.append("atmospheric_correction_applied_to_record")
    if not isinstance(mask, dict):
        missing.append("numeric_atmospheric_transmittance_mask")
        return {"valid": False, "missing_evidence": missing, "invalid_evidence": invalid}
    if not mask.get("source"):
        missing.append("atmospheric_mask_source")
    axis = mask.get("wavelength_um")
    transmittance = mask.get("transmittance")
    intervals = mask.get("excluded_intervals_um")
    mode = None
    coverage = None
    if axis is not None or transmittance is not None:
        mode = "transmittance_threshold"
        if not isinstance(axis, list) or not isinstance(transmittance, list) or len(axis) != len(transmittance) or len(axis) < 2:
            invalid.append("transmittance_axis_and_values_must_have_same_length_at_least_two")
        elif any(not _numeric(value) for value in axis + transmittance):
            invalid.append("transmittance_axis_and_values_must_be_finite_numeric")
        elif any(b <= a for a, b in zip(axis, axis[1:])):
            invalid.append("transmittance_wavelength_axis_must_be_strictly_increasing")
        elif any(not 0.0 <= value <= 1.0 for value in transmittance):
            invalid.append("transmittance_values_must_be_between_zero_and_one")
        else:
            coverage = [axis[0], axis[-1]]
    elif intervals is not None:
        mode = "excluded_intervals"
        if not isinstance(intervals, list) or not intervals:
            invalid.append("excluded_intervals_must_be_nonempty")
        else:
            for interval in intervals:
                if not isinstance(interval, list) or len(interval) != 2 or any(not _numeric(value) for value in interval) or interval[0] >= interval[1]:
                    invalid.append("invalid_excluded_wavelength_interval")
            coverage = mask.get("spectral_range")
            if not isinstance(coverage, list) or len(coverage) != 2 or any(not _numeric(value) for value in coverage) or coverage[0] >= coverage[1]:
                missing.append("atmospheric_mask_spectral_range_for_excluded_intervals")
    else:
        missing.append("transmittance_arrays_or_excluded_intervals")
    threshold = mask.get("minimum_transmittance", 0.1)
    if not _numeric(threshold) or not 0.0 <= threshold <= 1.0:
        invalid.append("minimum_transmittance_must_be_between_zero_and_one")
    if _numeric(wavelength) and coverage and isinstance(coverage, list) and len(coverage) == 2 and all(_numeric(value) for value in coverage):
        if not coverage[0] <= wavelength <= coverage[1]:
            missing.append("atmospheric_mask_target_wavelength_coverage")
    return {
        "valid": not missing and not invalid,
        "missing_evidence": sorted(set(missing)),
        "invalid_evidence": sorted(set(invalid)),
        "mask_mode": mode,
        "mask_coverage": coverage,
        "minimum_transmittance": threshold,
        "correction_application_independently_verified": False,
    }


def apply_atmospheric_mask(curves, metadata):
    """Return masked curve copies; invalid points become NaN for segment QA."""
    metadata = metadata or {}
    mask = metadata.get("atmospheric_transmittance_mask") or {}
    axis = mask.get("wavelength_um")
    values = mask.get("transmittance")
    intervals = mask.get("excluded_intervals_um")
    threshold = mask.get("minimum_transmittance", 0.1)
    output = {}
    rows = []
    for record, raw in (curves or {}).items():
        x = list(raw.get("x") or [])
        y = list(raw.get("y") or [])
        masked_indices = []
        if axis is not None and values is not None:
            for index, wavelength in enumerate(x):
                if not _numeric(wavelength) or wavelength < axis[0] or wavelength > axis[-1]:
                    continue
                upper = next((i for i, value in enumerate(axis) if value >= wavelength), len(axis) - 1)
                lower = max(0, upper - 1)
                if axis[upper] == axis[lower]:
                    local = values[upper]
                else:
                    fraction = (wavelength - axis[lower]) / (axis[upper] - axis[lower])
                    local = values[lower] + fraction * (values[upper] - values[lower])
                if local < threshold:
                    masked_indices.append(index)
        else:
            for index, wavelength in enumerate(x):
                if any(left <= wavelength <= right for left, right in intervals or []):
                    masked_indices.append(index)
        for index in masked_indices:
            y[index] = float("nan")
        value = dict(raw, x=x, y=y)
        application = {
            "applied": True, "masked_point_count": len(masked_indices),
            "input_point_count": len(x), "mask_mode": "transmittance_threshold" if axis is not None else "excluded_intervals",
        }
        value["atmospheric_mask_application"] = application
        output[record] = value
        rows.append(dict(application, record=record))
    return output, {
        "applied": True, "records": rows,
        "minimum_transmittance": threshold if axis is not None else None,
        "mask_source": mask.get("source"),
        "correction_source": (metadata.get("atmospheric_correction") or {}).get("source"),
        "residual_atmospheric_review_required": True,
    }


def observing_condition(wavelength, metadata):
    metadata = metadata or {}
    context = metadata.get("acquisition_context") or "unspecified"
    atmospheric_targets = []
    if isinstance(wavelength, (int, float)):
        if any(abs(wavelength - target) <= tolerance for target, tolerance in ((0.76, 0.02), (1.4, 0.06), (1.6, 0.03), (1.9, 0.06), (2.01, 0.025), (2.06, 0.025), (3.0, 0.10))):
            atmospheric_targets.append(wavelength)
    if not atmospheric_targets:
        return {"status": "not_applicable", "state": "no_atmosphere_sensitive_diagnostic_target"}
    if context in EARTH_REMOTE:
        validation = atmospheric_correction_validation(wavelength, metadata)
        if validation["valid"]:
            return {
                "status": "satisfied", "state": "structured_correction_and_numeric_transmittance_mask_validated",
                "satisfied_evidence": ["atmospheric_correction", "atmospheric_transmittance_mask"],
                "diagnostic_availability": "applicable_after_declared_correction_and_mask",
                "correction_validation": validation,
                "residual_atmospheric_review_required": True,
                "physical_absence_proven": False,
            }
        alternative = (
            "2.2um_CR_shape_for_kaolinite_halloysite"
            if isinstance(wavelength, (int, float)) and abs(wavelength - 1.9) <= 0.06
            and metadata.get("diagnostic_question") == "kaolinite_halloysite"
            else "question_specific_alternative_diagnostic_required"
        )
        return {
            "status": "evidence_missing", "state": "diagnostic_window_not_testable_earth_atmosphere",
            "diagnostic_availability": "not_testable_atmospheric_window",
            "missing_evidence": validation["missing_evidence"] + validation["invalid_evidence"],
            "correction_validation": validation,
            "user_suppliable_evidence": ["structured_atmospheric_correction", "numeric_atmospheric_transmittance_mask"],
            "resolution_actions": ["Use a laboratory record or supply provenance-tagged correction plus a numeric mask covering the target; apply the mask before geometry and use only a question-specific alternative diagnostic."],
            "alternative_diagnostic": alternative,
            "physical_absence_proven": False,
            "evidence_scope": "observing_condition_not_testable_not_physical_absence",
        }
    if context == "unspecified" or context not in AIRLESS:
        return {
            "status": "evidence_missing", "state": "acquisition_context_required_for_atmosphere_sensitive_target",
            "diagnostic_availability": "not_testable_acquisition_context_missing_or_unrecognized",
            "missing_evidence": ["acquisition_context"],
            "user_suppliable_evidence": ["acquisition_context", "atmospheric_correction", "atmospheric_transmittance_mask"],
            "resolution_actions": ["Declare laboratory, Earth-atmosphere remote or airless-body acquisition before using the diagnostic window."],
            "physical_absence_proven": False,
        }
    return {
        "status": "satisfied", "state": "laboratory_or_airless_body_no_atmospheric_window_restriction",
        "diagnostic_availability": "applicable",
        "satisfied_evidence": ["acquisition_context"], "physical_absence_proven": False,
    }


def wavelength_axis(wavelength, metadata, position_tolerance_um=0.02):
    """Check independent standard-scan residuals over a declared valid range."""
    metadata = metadata or {}
    if not _numeric(wavelength):
        return {
            "status": "not_applicable", "state": "no_absolute_wavelength_target",
            "diagnostic_availability": "not_applicable_by_rule_scope",
            "composition_shift_inferred": False,
            "circular_target_self_calibration_allowed": False,
        }
    if not _numeric(position_tolerance_um) or position_tolerance_um <= 0:
        return {
            "status": "evidence_missing", "state": "invalid_position_tolerance",
            "missing_evidence": ["positive_finite_position_tolerance_um"],
            "composition_shift_inferred": False,
            "circular_target_self_calibration_allowed": False,
        }
    calibration = metadata.get("wavelength_calibration")
    missing = []
    invalid = []
    if not isinstance(calibration, dict):
        missing.append("structured_wavelength_calibration")
        calibration = {}
    if not calibration.get("source") or not calibration.get("method"):
        missing.append("wavelength_calibration_source_and_method")
    if calibration.get("independent_standard_scan") is not True:
        missing.append("independent_standard_scan_declaration")
    valid_range = calibration.get("valid_range_um")
    if not isinstance(valid_range, list) or len(valid_range) != 2 or any(not _numeric(value) for value in valid_range) or valid_range[0] >= valid_range[1]:
        missing.append("wavelength_calibration_valid_range_um")
    elif not valid_range[0] <= wavelength <= valid_range[1]:
        missing.append("wavelength_calibration_target_coverage")
    standards = calibration.get("standards")
    if not isinstance(standards, list) or not standards:
        missing.append("independent_wavelength_standards")
        standards = []
    rows = []
    for index, standard in enumerate(standards):
        if not isinstance(standard, dict):
            invalid.append(f"standard_{index}_not_a_mapping")
            continue
        required = ("reference_um", "measured_um", "uncertainty_um")
        if any(not _numeric(standard.get(key)) for key in required):
            invalid.append(f"standard_{index}_reference_measured_uncertainty_numeric_required")
            continue
        if standard["reference_um"] <= 0 or standard["uncertainty_um"] < 0:
            invalid.append(f"standard_{index}_physical_domain_invalid")
            continue
        if not standard.get("standard_record") or standard.get("independent_of_target") is not True:
            missing.append(f"standard_{index}_independent_record_declaration")
        residual = abs(standard["measured_um"] - standard["reference_um"]) + standard["uncertainty_um"]
        rows.append({
            "standard_record": standard.get("standard_record"),
            "reference_um": standard["reference_um"], "measured_um": standard["measured_um"],
            "uncertainty_um": standard["uncertainty_um"], "residual_with_uncertainty_um": residual,
        })
    max_residual = max((row["residual_with_uncertainty_um"] for row in rows), default=None)
    if missing or invalid or max_residual is None:
        return {
            "status": "evidence_missing", "state": "independent_wavelength_calibration_evidence_incomplete",
            "diagnostic_availability": "not_testable_axis_calibration_missing",
            "missing_evidence": sorted(set(missing)) + sorted(set(invalid)),
            "standard_residuals": rows, "max_residual_with_uncertainty_um": max_residual,
            "position_tolerance_um": position_tolerance_um,
            "circular_target_self_calibration_allowed": False,
            "composition_shift_inferred": False,
        }
    passed = max_residual <= position_tolerance_um
    return {
        "status": "satisfied" if passed else "violated",
        "state": "wavelength_axis_calibration_residual_within_tolerance" if passed else "wavelength_axis_calibration_residual_exceeds_tolerance",
        "diagnostic_availability": "applicable" if passed else "not_testable_axis_calibration_residual",
        "satisfied_evidence": ["independent_standard_scans", "valid_wavelength_range", "reference_measured_positions", "combined_uncertainty"] if passed else [],
        "missing_evidence": ["wavelength_calibration_residual_within_target_tolerance"] if not passed else [],
        "standard_residuals": rows, "max_residual_with_uncertainty_um": max_residual,
        "position_tolerance_um": position_tolerance_um, "valid_range_um": valid_range,
        "calibration_provenance_independently_verified": False,
        "circular_target_self_calibration_allowed": False,
        "composition_shift_inferred": False,
        "known_reference_examples": ["well_crystallized_kaolinite_2.2086±0.0003um", "rare_earth_visible_standards_with_declared_reference_positions"],
        "evidence_scope": "Clark_1999_section8.0",
    }


def reference_standard(wavelength, metadata):
    """Check declared white-reference residual against a numeric tolerance."""
    metadata = metadata or {}
    if not _numeric(wavelength) or wavelength < 2.14:
        return {"status": "not_applicable", "state": "no_longwave_white_standard_target"}
    correction = metadata.get("white_standard_correction")
    missing = []
    if not isinstance(correction, dict):
        missing.append("structured_white_standard_correction")
        correction = {}
    if not correction.get("source") or not correction.get("standard"):
        missing.append("white_standard_source_and_type")
    if correction.get("applied_to_record") is not True:
        missing.append("white_standard_correction_applied_to_record")
    residual = correction.get("residual_max_abs")
    tolerance = correction.get("residual_tolerance_abs")
    if not _numeric(residual) or residual < 0:
        missing.append("nonnegative_finite_white_standard_residual_max_abs")
    if not _numeric(tolerance) or tolerance < 0:
        missing.append("nonnegative_finite_white_standard_residual_tolerance_abs")
    if missing:
        return {
            "status": "evidence_missing", "state": "white_standard_residual_evidence_incomplete",
            "diagnostic_availability": "not_testable_reference_standard_missing",
            "missing_evidence": sorted(set(missing)),
            "user_suppliable_evidence": ["structured_white_standard_correction"],
            "resolution_actions": ["Supply standard type, provenance, applied correction and numeric residual/tolerance; wavelength calibration is evaluated separately."],
            "uncorrected_2.14um_feature_is_diagnostic": False,
        }
    passed = residual <= tolerance
    return {
        "status": "satisfied" if passed else "violated",
        "state": "white_standard_residual_within_declared_tolerance" if passed else "white_standard_residual_exceeds_declared_tolerance",
        "diagnostic_availability": "applicable" if passed else "not_testable_reference_standard_residual",
        "satisfied_evidence": ["white_standard_correction", "white_standard_residual_budget"] if passed else [],
        "missing_evidence": [] if passed else ["white_standard_residual_within_declared_tolerance"],
        "residual_max_abs": residual, "residual_tolerance_abs": tolerance,
        "residual_to_tolerance_ratio": residual / tolerance if tolerance > 0 else (0.0 if residual == 0 else None),
        "standard": correction.get("standard"), "source": correction.get("source"),
        "correction_provenance_independently_verified": False,
        "white_standard_residual_is_mineral_absorption": False,
        "uncorrected_2.14um_feature_is_diagnostic": False,
        "evidence_scope": "Clark_1999_section8.0",
    }


def bandwidth_sampling(feature, metadata):
    """Report measurement limits without turning non-testability into a veto.

    Clark's 25 nm example is a detail-loss regime for a subtle 2.2 µm shape,
    not a universal mineral-band rejection threshold.  Sampling and FWHM are
    retained separately because Clark's Nyquist wording is not consistent
    enough to serve as a computational key.
    """
    metadata = metadata or {}
    modifiers = set(feature.get("modifiers") or [])
    subtle = bool(modifiers & {"shoulder", "doublet", "narrow", "sharp", "weak"}) or feature.get("feature_type") in {"inflection", "peak"}
    if not subtle:
        return {"status": "not_applicable", "state": "no_subtle_shape_resolution_requirement"}
    values = {key: metadata.get(key) for key in ("fwhm_um", "spectral_sampling_um", "snr")}
    missing = [key for key, value in values.items() if value in (None, "", [])]
    invalid = [
        key for key, value in values.items()
        if key not in missing and (
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value <= 0
        )
    ]
    if missing or invalid:
        return {
            "status": "evidence_missing", "state": "bandwidth_sampling_SNR_required_for_subtle_shape",
            "diagnostic_availability": "not_testable_resolution_or_sampling_metadata",
            "missing_evidence": missing + [f"positive_finite_{key}" for key in invalid],
            "user_suppliable_evidence": ["fwhm_um", "spectral_sampling_um", "snr"],
            "resolution_actions": ["Supply positive, finite, provenance-tagged FWHM, sampling and feature-appropriate SNR before accepting subtle shape."],
        }
    fwhm = float(values["fwhm_um"])
    sampling = float(values["spectral_sampling_um"])
    snr = float(values["snr"])
    review_flags = []
    if fwhm > 0.025 or sampling > 0.025:
        review_flags.append("Clark_25nm_subtle_detail_loss_regime_requires_target_specific_review")
    return {
        "status": "evidence_missing" if review_flags else "satisfied",
        "state": "target_specific_resolution_review_required" if review_flags else "measurement_resolution_metadata_satisfied",
        "diagnostic_availability": "not_testable_resolution_or_sampling" if review_flags else "applicable",
        "resolution_review_flags": review_flags,
        "resolution_failures": [],
        "fwhm_um": fwhm, "spectral_sampling_um": sampling, "snr": snr,
        "sampling_to_fwhm_ratio": sampling / fwhm,
        "half_fwhm_universal_veto_applied": False,
        "satisfied_evidence": [] if review_flags else ["fwhm_um", "spectral_sampling_um", "snr"],
        "missing_evidence": ["target_specific_forward_resolution_review"] if review_flags else [],
        "resolution_actions": ["Use target-specific forward bandpass degradation and noise review; do not convert resolution limits into physical absence or a hypothesis veto."],
        "evidence_scope": "Clark_1999_section1.3_Figures1a_1b_2",
    }


def cross_family_2p3(wavelength, metadata):
    metadata = metadata or {}
    if not isinstance(wavelength, (int, float)) or not 2.28 <= wavelength <= 2.36:
        return {"status": "not_applicable", "state": "outside_2.3um_cross_family_window"}
    alternatives = metadata.get("family_alternatives") or {}
    required = ["carbonate_companion_review", "organic_CH_companion_review", "metal_OH_companion_review", "resolution_review"]
    missing = [key for key in required if alternatives.get(key) not in {"satisfied", "violated"}]
    return {
        "status": "evidence_missing" if missing else "satisfied",
        "state": "2.3um_family_attribution_unresolved" if missing else "2.3um_family_alternatives_evaluated",
        "missing_evidence": missing,
        "user_suppliable_evidence": required,
        "resolution_actions": ["Evaluate carbonate 2.50–2.55 µm companions, organic C–H 1.70/1.15/3.4 µm companions and metal–OH 2.2–2.3 µm context at the declared resolution."],
        "competing_explanations": ["metal_OH", "carbonate", "organic_C_H"],
        "single_2.3um_band_proves_family": False,
        "evidence_scope": "Clark_1999_sections3.2.1_3.2.2_4.1_4.3",
    }


def restrahlen_scope(wavelength, feature_type, metadata):
    if not _numeric(wavelength) or wavelength < 3.0:
        return {"status": "not_applicable", "state": "no_MIR_optical_context_target"}
    shape_scope = {
        "peak": "MIR_Reststrahlen_reflection_maximum_candidate",
        "band": "MIR_reflection_minimum_Christensen_or_absorption_candidate",
    }.get(feature_type, "MIR_region_or_edge_optical_context_required")
    return {
        "status": "evidence_missing", "state": shape_scope,
        "diagnostic_availability": "not_testable_MIR_optical_context",
        "missing_evidence": ["complex_refractive_index_resonance", "surface_and_measurement_geometry", "thermal_emission_and_temperature_context", "independent_structural_evidence"],
        "user_suppliable_evidence": ["complex_refractive_index_resonance", "surface_and_measurement_geometry", "thermal_emission_and_temperature_context", "independent_structural_evidence"],
        "resolution_actions": ["Evaluate MIR reflection maxima, minima and regional shapes with n/K, measurement geometry and thermal-emission context; do not apply an ordinary VNIR absorption-trough or saturation-peak model."],
        "feature_type": feature_type,
        "legacy_feature_type_alone_sufficient": False,
        "absorption_trough_depth_applied": False,
        "ordinary_VNIR_saturation_inference_allowed": False,
        "execution_state": "guard_only_MIR_forward_model_not_implemented",
        "evidence_scope": "Clark_1999_sections2.1_2.2_3.2_Figures4a_11",
    }


def raw_continuum(records, requirements):
    """Apply caller-declared raw albedo/slope vetoes to anchored records."""
    if not requirements:
        return {"status": "not_applicable", "state": "no_rule_specific_raw_continuum_requirements"}
    tolerance = requirements.get("flat_slope_tolerance")
    if tolerance is not None and (not _numeric(tolerance) or tolerance < 0):
        return {"status": "evidence_missing", "state": "invalid_flat_slope_tolerance", "missing_evidence": ["nonnegative_finite_flat_slope_tolerance"]}
    rows = []
    for record in records or []:
        measurement = record.get("measurement")
        scale_comparable = measurement == "AREF" or record.get("raw_level_scale_comparable") is True
        if not scale_comparable:
            rows.append({
                "record": record.get("record"), "measurement": measurement,
                "status": "evidence_missing", "diagnostic_availability": "not_testable_raw_reflectance_scale",
                "failures": [], "missing_evidence": ["AREF_or_declared_raw_level_scale_calibration"],
                "raw_level_scale_comparable": False,
            })
            continue
        left = record.get("continuum_left_reflectance")
        right = record.get("continuum_right_reflectance")
        slope = record.get("raw_continuum_slope_per_um")
        failures = []
        invalid = False
        if left is None or right is None or slope is None:
            failures.append("raw_continuum_fields_missing")
        elif not (_numeric(left) and _numeric(right) and _numeric(slope)):
            failures.append("raw_continuum_fields_non_finite_or_non_numeric")
            invalid = True
        else:
            minimum = requirements.get("min_reflectance")
            maximum = requirements.get("max_reflectance")
            if minimum is not None and min(left, right) < minimum:
                failures.append("raw_reflectance_below_rule_minimum")
            if maximum is not None and max(left, right) > maximum:
                failures.append("raw_reflectance_above_rule_maximum")
            expected = requirements.get("slope")
            if expected == "rising" and slope <= 0:
                failures.append("raw_continuum_slope_not_rising")
            elif expected == "falling" and slope >= 0:
                failures.append("raw_continuum_slope_not_falling")
            elif expected == "flat" and abs(slope) > requirements.get("flat_slope_tolerance", 0.0):
                failures.append("raw_continuum_slope_not_flat")
        rows.append({
            "record": record.get("record"),
            "measurement": measurement, "raw_level_scale_comparable": True,
            "status": "evidence_missing" if failures == ["raw_continuum_fields_missing"] or invalid else "violated" if failures else "satisfied",
            "failures": failures,
            "missing_evidence": failures if invalid else (["raw_continuum_endpoints", "raw_continuum_slope"] if failures == ["raw_continuum_fields_missing"] else []),
            "continuum_left_reflectance": left, "continuum_right_reflectance": right,
            "raw_continuum_slope_per_um": slope,
        })
    if not rows:
        return {
            "status": "evidence_missing", "state": "raw_continuum_records_missing",
            "missing_evidence": ["raw_continuum_endpoints", "raw_continuum_slope"],
        }
    violated = [row for row in rows if row["status"] == "violated"]
    missing = [row for row in rows if row["status"] == "evidence_missing"]
    return {
        "status": "violated" if violated else "evidence_missing" if missing else "satisfied",
        "state": "raw_continuum_veto_triggered" if violated else "raw_continuum_measurement_scale_or_fields_missing" if missing else "raw_continuum_preconditions_satisfied",
        "records": rows,
        "requirements": requirements,
        "missing_evidence": sorted({key for row in missing for key in row.get("missing_evidence", ["raw_continuum_endpoints", "raw_continuum_slope"])}) if missing else [],
        "threshold_scope": "rule_specific_not_universal",
        "CR_match_can_override_raw_veto": False,
    }
