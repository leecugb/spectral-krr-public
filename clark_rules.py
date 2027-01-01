#!/usr/bin/env python3
"""Apply Clark-derived physical inference guards without new adjudication.

The guards constrain computation and interpretation. They do not certify mineral
identity, alter the expert-reviewed library, or request another adjudication.
"""
import copy
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))
import analyze as A
import physical_guards as PG

DEFAULT_REGISTRY = ROOT / "clark_rules.json"


def load_registry(path=DEFAULT_REGISTRY):
    registry = json.loads(Path(path).read_text(encoding="utf-8"))
    if registry.get("schema") != "clark-spectral-rules/1.0":
        raise ValueError("unsupported Clark rule schema")
    rules = registry.get("rules") or []
    ids = [rule.get("id") for rule in rules]
    if len(ids) != len(set(ids)) or any(not value for value in ids):
        raise ValueError("Clark rule IDs must be nonempty and unique")
    required = {"source", "required_evidence", "forbidden_inference", "writeback_eligible"}
    for rule in rules:
        if required - rule.keys():
            raise ValueError(f"incomplete Clark rule: {rule.get('id')}")
        if rule["writeback_eligible"] is not False:
            raise ValueError("Clark rules cannot write back")
    return registry


def _text(sample, feature, packet):
    proposition = packet.get("source_proposition", {})
    sentences = []
    for item in proposition.get("source_sentences") or []:
        sentences.append(item.get("text", "") if isinstance(item, dict) else str(item))
    return " ".join(sentences + [feature.get("semantic") or "", proposition.get("expert_text_immutable") or ""])


def _same_record_water_pair(curves, noise_multiplier=3.0, center_tolerance=0.02):
    """Evaluate directional 1.4/1.9 µm evidence on each record.

    A qualified 1.9 µm band supports molecular water.  A qualified 1.4 µm
    band with a qualified 1.9 µm non-detection supports an OH-only candidate;
    missing, internally interrupted or atmospherically unusable 1.9 µm
    coverage does not.
    """
    records = []
    for record, raw in (curves or {}).items():
        x, y, input_qa = A.clean_with_qa(raw.get("x") or [], raw.get("y") or [])
        components = {}
        for center in (1.4, 1.9):
            left, right = center - 0.03, center + 0.03
            global_coverage = bool(x) and x[0] <= left and right <= x[-1]
            segment = A.contiguous_segment(input_qa, left, right) if x else None
            base = {"contiguous_segment": segment}
            if segment is None:
                if not global_coverage:
                    status = "no_spectrum_coverage"
                    availability = "not_testable_no_spectrum_coverage"
                elif input_qa.get("channel_gap_count"):
                    status = "not_testable_channel_gap"
                    availability = "not_testable_channel_gap"
                else:
                    status = "insufficient_contiguous_coverage"
                    availability = "not_testable_contiguous_interval"
                components[str(center)] = dict(
                    base, status=status, diagnostic_availability=availability,
                    band_pos=None, depth=0.0, position_compatible=False,
                    geometry_status_before_noise=status,
                    qualified_non_detection=False,
                )
                continue
            points = [
                (xv, yv) for xv, yv in zip(x, y)
                if segment["left"] - 1e-12 <= xv <= segment["right"] + 1e-12
            ]
            sx = [point[0] for point in points]
            sy = [point[1] for point in points]
            local_y = [value for wavelength, value in zip(sx, sy) if abs(wavelength - center) <= 0.03]
            sigma = A.noise_sigma(local_y) if len(local_y) >= 3 else A.noise_sigma(sy)
            median = sorted(local_y)[len(local_y) // 2] if local_y else 1.0
            if median == 0:
                median = 1.0
            floor = max(0.003, noise_multiplier * sigma / median)
            geometry = A.anchored_band(sx, sy, center, floor, center_tolerance=center_tolerance)
            components[str(center)] = dict(
                base,
                status=geometry["status"],
                band_pos=geometry["center"],
                depth=geometry["depth"],
                position_compatible=geometry["position_compatible"],
                geometry_status_before_noise=geometry["geometry_status_before_noise"],
                depth_floor=floor,
                qualified_non_detection=(
                    geometry["status"] == "noise_level"
                    and geometry["position_compatible"]
                    and geometry["geometry_status_before_noise"] == "ok"
                ),
            )
        coverage = all(components[str(center)].get("contiguous_segment") for center in (1.4, 1.9))
        oh_detected, water_detected = (
            components[key]["status"] == "ok" and components[key]["position_compatible"] is True
            for key in ("1.4", "1.9")
        )
        pair = oh_detected and water_detected
        oh_only = oh_detected and components.get("1.9", {}).get("qualified_non_detection", False)
        if pair:
            interpretation = "molecular_water_supported_same_record_1.4_and_1.9"
        elif water_detected:
            interpretation = "molecular_water_supported_by_1.9"
        elif oh_only:
            interpretation = "hydroxyl_only_candidate_1.4_with_qualified_1.9_non_detection"
        elif coverage:
            interpretation = "unresolved_no_qualified_water_or_OH_interpretation"
        else:
            interpretation = "unresolved_same_record_contiguous_coverage_missing"
        records.append({
            "record": record,
            "sensor": raw.get("sensor"),
            "measurement": raw.get("measurement"),
            "input_qa": input_qa,
            "same_record_coverage": coverage,
            "components": components,
            "qualified_absorption_pair": pair,
            "water_present_supported": water_detected,
            "hydroxyl_only_candidate": oh_only,
            "interpretation": interpretation,
            "physical_absence_proven": False,
            "noise_multiplier": noise_multiplier,
            "center_tolerance_um": center_tolerance,
        })
    return records


def _geometry_records(value):
    """Flatten nested ratio/fingerprint records without inventing evidence."""
    if isinstance(value, dict):
        if any(key in value for key in ("band_pos", "cr_band_pos", "raw_band_pos", "depth", "depth_definition", "peak_pos", "prominence", "cr_morphology_max_pos")):
            yield value
        for child in value.values():
            if isinstance(child, (dict, list)):
                yield from _geometry_records(child)
    elif isinstance(value, list):
        for child in value:
            yield from _geometry_records(child)


def _continuum_evidence(evaluation, execution_kind=None):
    records = list(_geometry_records((evaluation or {}).get("records") or []))
    shoulder_mode = execution_kind in {"fingerprint_endpoint_linear_CR_shoulder", "fingerprint_truncated_CR_shoulder"}
    reviews = []
    for record in records:
        endpoints = record.get("continuum_endpoints") or record.get("endpoints") or record.get("fingerprint_interval")
        if not endpoints and record.get("full_left") is not None and record.get("full_right") is not None:
            endpoints = [record["full_left"], record["full_right"]]
        raw_position = record.get("raw_band_pos", record.get("raw_peak_pos"))
        cr_position = record.get("cr_band_pos", record.get("band_pos", record.get("peak_pos", record.get("cr_morphology_max_pos"))))
        definition = record.get("depth_definition") or record.get("prominence_definition") or record.get("geometry_model")
        present = {
            "continuum_endpoints": bool(endpoints and len(endpoints) == 2),
            "raw_band_pos": True if shoulder_mode else raw_position is not None,
            "cr_band_pos": cr_position is not None,
            "depth_definition": bool(definition),
        }
        reviews.append({
            "record": record.get("record"),
            "satisfied": [key for key, ok in present.items() if ok],
            "missing": [key for key, ok in present.items() if not ok],
        })
    satisfied = sorted({key for row in reviews for key in row["satisfied"]})
    missing = sorted({key for row in reviews for key in row["missing"]})
    if not records:
        missing = ["continuum_endpoints", "raw_band_pos", "cr_band_pos", "depth_definition"]
    return {
        "status": "satisfied" if records and not missing else "evidence_missing",
        "satisfied_evidence": satisfied,
        "missing_evidence": missing,
        "record_evidence_review": reviews,
    }


def evaluate_clark_context(sample, feature, packet, curves=None, evaluation=None, registry=None, noise_multiplier=3.0, center_tolerance=0.02, measurement_metadata=None, execution_kind=None):
    """Return measured guards and explicitly scoped expert-prior rules."""
    registry = registry or load_registry()
    known = {rule["id"]: rule for rule in registry["rules"]}
    text = _text(sample, feature, packet)
    proposition = packet["source_proposition"]
    kind = proposition["type"]
    target = proposition.get("target") or {}
    wavelength = target.get("wavelength")
    triggered = []
    guard_states = []
    scope_guard_states = []

    def add(rule_id, status="evidence_missing", satisfied_evidence=None, missing_evidence=None,
            user_suppliable_evidence=None, resolution_actions=None, state_binding=False, **detail):
        rule = known[rule_id]
        scope_guard_states.append(status)
        if state_binding:
            guard_states.append(status)
        missing = list(missing_evidence or [])
        if status == "evidence_missing" and missing_evidence is None:
            missing = list(rule["required_evidence"])
        triggered.append({
            "rule_id": rule_id,
            "source": rule["source"],
            "forbidden_inference": rule["forbidden_inference"],
            "status": status,
            "satisfied_evidence": satisfied_evidence or [],
            "missing_evidence": missing,
            "user_suppliable_evidence": user_suppliable_evidence or [],
            "resolution_actions": resolution_actions or [],
            "state_binding": state_binding,
            **detail,
        })

    fm_geometry_evaluated = execution_kind == "fingerprint_match" and any(
        "r2" in record
        for part in (evaluation or {}).get("records", [])
        for record in part.get("records", [])
    )
    cr_kind = (execution_kind or kind) in {"band_observation", "band_depth_ratio", "peak_observation", "fingerprint_endpoint_linear_CR_peak", "fingerprint_endpoint_linear_CR_shoulder", "fingerprint_truncated_CR_shoulder", "jarosite_hydronium_shoulder_observation", "illite_fe_oh_parent_shoulder_observation"} or fm_geometry_evaluated
    if cr_kind:
        continuum = _continuum_evidence(evaluation, execution_kind=execution_kind)
        add(
            "continuum_division",
            status=continuum["status"],
            state="raw_and_CR_geometry_fields_verified" if continuum["status"] == "satisfied" else "raw_and_CR_geometry_evidence_incomplete",
            satisfied_evidence=continuum["satisfied_evidence"],
            missing_evidence=continuum["missing_evidence"],
            record_evidence_review=continuum["record_evidence_review"],
            evidence_scope="computed_spectral_geometry",
            state_binding=False,
        )
        add(
            "depth_not_abundance",
            status="not_applicable",
            state="abundance_not_evaluated",
            H_state="not_independently_evaluated",
            abundance_quantification_performed=False,
            evidence_scope="interpretation_boundary_not_a_measurement_pass",
            state_binding=False,
        )
    else:
        add("continuum_division", status="not_applicable", state="no_CR_geometry_computed_for_this_type", evidence_scope="not_applicable", state_binding=False)
        add("depth_not_abundance", status="not_applicable", state="no_band_depth_computed_for_this_type", evidence_scope="not_applicable", state_binding=False)

    metadata = measurement_metadata or feature.get("measurement_metadata") or sample.get("measurement_metadata") or {}
    record_inventory = []
    for record, raw in (curves or {}).items():
        axis = [value for value in (raw.get("x") or []) if isinstance(value, (int, float)) and math.isfinite(value)]
        record_inventory.append({
            "record": record, "sensor": raw.get("sensor"), "measurement": raw.get("measurement"),
            "spectral_range": [min(axis), max(axis)] if axis else None,
            "source_provenance": "current_card_SPECTRA_record_identity",
            "display_grid_is_not_instrument_FWHM": True,
        })
    observed_ranges = [row["spectral_range"] for row in record_inventory if row["spectral_range"]]
    spectral_range = metadata.get("spectral_range") or (observed_ranges if record_inventory and len(observed_ranges) == len(record_inventory) else None)
    metadata_requirements = {
        "spectral_range": spectral_range,
        "spectral_sampling": metadata.get("spectral_sampling_um"),
        "bandwidth": metadata.get("fwhm_um"),
        "signal_to_noise": metadata.get("snr"),
    }
    missing_metadata = [key for key, value in metadata_requirements.items() if value in (None, "", [])]
    for key in ("spectral_sampling", "bandwidth", "signal_to_noise"):
        value = metadata_requirements[key]
        if key not in missing_metadata and (
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value <= 0
        ):
            missing_metadata.append(key + "_positive_finite_required")
    add(
        "measurement_preconditions",
        status="satisfied" if not missing_metadata else "evidence_missing",
        state="record_range_and_instrument_metadata_supplied" if not missing_metadata else "sensor_sampling_FWHM_and_SNR_not_fully_calibrated",
        satisfied_evidence=[] if missing_metadata else list(metadata_requirements),
        missing_evidence=missing_metadata,
        user_suppliable_evidence=["spectral_sampling", "bandwidth", "signal_to_noise"],
        resolution_actions=["Supply provenance-tagged per-record FWHM, sampling and feature-appropriate SNR before instrument-level attribution; observed range is read from each record."],
        evidence_scope="record_range_and_user_supplied_instrument_metadata",
        record_measurement_inventory=record_inventory,
        measurement_mode_cross_record_comparison_allowed=False,
        state_binding=False,
    )
    add("observing_condition_diagnostic_availability", **PG.observing_condition(wavelength, metadata))
    add("wavelength_axis_calibration_guard", **PG.wavelength_axis(wavelength, metadata, position_tolerance_um=center_tolerance))
    add("reference_standard_artifact_guard", **PG.reference_standard(wavelength, metadata))
    add("bandwidth_sampling_resolution_guard", **PG.bandwidth_sampling(feature, metadata))
    add("band_2p3_cross_family_disambiguation", **PG.cross_family_2p3(wavelength, metadata))
    add("restrahlen_shape_guard", **PG.restrahlen_scope(wavelength, feature.get("feature_type"), metadata))
    if execution_kind == "fingerprint_match":
        raw_continuum_records = [
            record
            for part in (evaluation or {}).get("records", [])
            for record in part.get("records", [])
        ]
    else:
        raw_continuum_records = (evaluation or {}).get("records", []) if cr_kind else []
    add(
        "raw_continuum_sanity",
        **PG.raw_continuum(
            raw_continuum_records,
            metadata.get("raw_continuum_requirements") if cr_kind else None,
        ),
    )

    coating_text = re.search(r"coating|coated|underlying|underlayer|transmission edge|transparent", text, re.I)
    goethite_specific = "goethite" in sample["entry"].lower()
    if coating_text or (goethite_specific and "jarosite" in text.lower()):
        early_oh = goethite_specific and isinstance(wavelength, (int, float)) and abs(wavelength - 1.4) <= 0.05 and re.search(r"underlying|muscovite|hydroxyl|\boh\b|water", text, re.I)
        coating_missing = ["optical_thickness_evidence", "transmission_edge_behavior", "independent_phase_evidence"]
        coating_actions = ["Obtain wavelength-resolved transmission and independent phase evidence; the expert coating model assigns scope but does not measure optical thickness."]
        if early_oh:
            add(
                "coating_optical_thickness", status="evidence_missing",
                state="coating_dominant_early_OH_candidate_allowed", masking_state="candidate_not_proof",
                basis="existing_Goethite_progressive_model_and_underlying_1.4um_proposition",
                competing_explanations=["goethite_coating_OH_or_water", "underlying_muscovite", "other_OH_bearing_phase"],
                missing_evidence=coating_missing, user_suppliable_evidence=["independent_phase_evidence"],
                resolution_actions=coating_actions, evidence_scope="expert_prior_scope_not_measured", state_binding=False,
            )
        elif goethite_specific and wavelength is not None and wavelength < 1.5:
            add(
                "coating_optical_thickness", status="evidence_missing",
                state="coating_dominant_masking_unresolved", masking_state="unresolved",
                competing_explanations=["coating_absorption", "underlying_phase_absorption"],
                missing_evidence=coating_missing, user_suppliable_evidence=["independent_phase_evidence"],
                resolution_actions=coating_actions, evidence_scope="expert_prior_scope_not_measured", state_binding=False,
            )
        elif goethite_specific and wavelength is not None and wavelength > 1.5:
            add(
                "coating_optical_thickness", status="evidence_missing",
                state="underlying_visibility_allowed_candidate_only", masking_state="candidate_not_proof",
                competing_explanations=["goethite_coating_combination_band", "jarosite", "alunite_group_or_other_phase"],
                missing_evidence=coating_missing, user_suppliable_evidence=["independent_phase_evidence"],
                resolution_actions=coating_actions, evidence_scope="expert_prior_scope_not_measured", state_binding=False,
            )
        else:
            add(
                "coating_optical_thickness", status="evidence_missing",
                state="coating_transmission_geometry_unresolved", masking_state="unresolved",
                competing_explanations=["coating_absorption", "underlying_phase_absorption", "wavelength_dependent_scattering"],
                missing_evidence=coating_missing, user_suppliable_evidence=["independent_phase_evidence"],
                resolution_actions=coating_actions, evidence_scope="expert_prior_scope_not_measured", state_binding=False,
            )
    if re.search(r"\bmixture\b|\bintimate\b|\bareal\b|molecular mixture", text, re.I):
        add("mixture_model_required", status="evidence_missing", state="mixture_type_and_dominance_not_independently_established")
    if re.search(r"grain size|particle size|coarse|fine |finer|coarser|powder", text, re.I):
        add("grain_size_nonmonotonic", status="evidence_missing", state="grain_size_series_required")
    attributions = proposition.get("attribution_candidates") or []
    pair_target = isinstance(wavelength, (int, float)) and (
        abs(wavelength - 1.4) <= 0.06 or abs(wavelength - 1.9) <= 0.06
    )
    explicit_water_scope = bool(re.search(r"water|hydroxyl|\boh\b", text, re.I))
    if pair_target and (attributions or explicit_water_scope):
        acquisition = metadata.get("acquisition_context")
        observing = PG.observing_condition(wavelength, metadata)
        # A companion on another card record cannot qualify the declared observation.
        declared = (feature.get("source") or {}).get("record")
        pair_curves = {name: raw for name, raw in (curves or {}).items() if not declared or name == declared}
        pair_mask_application = None
        if acquisition in PG.EARTH_REMOTE and observing.get("status") == "satisfied":
            pair_curves, pair_mask_application = PG.apply_atmospheric_mask(pair_curves, metadata)
        pair_records = _same_record_water_pair(pair_curves, noise_multiplier, center_tolerance)
        pair_ok = any(record["qualified_absorption_pair"] for record in pair_records)
        water_supported = any(record["water_present_supported"] for record in pair_records)
        oh_only = any(record["hydroxyl_only_candidate"] for record in pair_records)
        coverage_ok = any(record["same_record_coverage"] for record in pair_records)
        atmospheric_unusable = acquisition in PG.EARTH_REMOTE and observing.get("status") != "satisfied"
        context_unresolved = acquisition not in (PG.EARTH_REMOTE | PG.AIRLESS)
        if atmospheric_unusable or context_unresolved:
            pair_status = "not_applicable" if atmospheric_unusable else "evidence_missing"
            pair_state = (
                "water_OH_pair_not_evaluable_earth_atmosphere_use_alternative_diagnostic"
                if atmospheric_unusable else "water_OH_pair_not_evaluable_acquisition_context_missing"
            )
            satisfied = []
            missing = (
                list(observing.get("missing_evidence") or ["structured_atmospheric_correction", "numeric_atmospheric_transmittance_mask"])
                if atmospheric_unusable else ["acquisition_context"]
            )
        else:
            pair_status = "satisfied" if pair_ok or water_supported or oh_only else "evidence_missing"
            pair_state = (
                "same_record_1.4_and_1.9_absorptions_qualified" if pair_ok
                else "molecular_water_supported_by_1.9" if water_supported
                else "hydroxyl_only_candidate_1.4_with_qualified_1.9_non_detection" if oh_only
                else "same_record_absorption_pair_not_qualified" if coverage_ok
                else "same_record_pair_coverage_missing"
            )
            satisfied = (
                ["same_record_1.4um", "same_record_1.9um"] if pair_ok
                else ["same_record_1.9um"] if water_supported
                else ["same_record_1.4um", "same_record_1.9um_qualified_non_detection"] if oh_only
                else []
            )
            missing = [] if pair_status == "satisfied" else ["same_record_1.4um", "same_record_1.9um"]
        add(
            "water_hydroxyl_pair",
            status=pair_status,
            state=pair_state,
            pair_records=pair_records,
            atmospheric_mask_application=pair_mask_application,
            observing_availability=observing,
            phase_scope=[item.get("label") for item in attributions if item.get("label")],
            satisfied_evidence=satisfied,
            missing_evidence=missing,
            user_suppliable_evidence=["same_record_1.4um", "same_record_1.9um"],
            resolution_actions=["Acquire or re-analyse same-record 1.4/1.9 µm evidence where measurable; require qualified geometry for 1.9 non-detection and use an allowed alternative diagnostic when the atmosphere blocks the window."],
            evidence_scope="typed_target_phase_directional_record_geometry",
            state_binding=False,
            directional_rule="1.9um supports molecular water; 1.4um with qualified 1.9um non-detection supports OH-only candidate",
            molecular_water_supported=water_supported and pair_status == "satisfied",
            hydroxyl_only_candidate=oh_only and pair_status == "satisfied",
            pair_records_used_for_interpretation=pair_status == "satisfied",
            unqualified_pair_observations_retained=bool(pair_records and pair_status != "satisfied"),
            pair_not_required_for_OH_only=True,
            physical_absence_proven=False,
            noise_multiplier=noise_multiplier,
            center_tolerance_um=center_tolerance,
        )
    if re.search(r"jarosite", text, re.I) and isinstance(wavelength, (int, float)) and 2.2 <= wavelength <= 2.35:
        add("jarosite_weak_combination", status="evidence_missing", state="candidate_only_independent_phase_evidence_required")
    if kind == "band_depth_ratio":
        overlap_records = []
        missing_geometry_records = []
        incompatible_position_records = []
        order_errors = []
        ratio_records = (evaluation or {}).get("records", [])
        order = (evaluation or {}).get("numerator_denominator_order") or {}
        numerator = order.get("numerator_center_um")
        denominator = order.get("denominator_center_um")
        order_declared = (
            isinstance(numerator, (int, float)) and not isinstance(numerator, bool)
            and isinstance(denominator, (int, float)) and not isinstance(denominator, bool)
            and math.isfinite(numerator) and math.isfinite(denominator)
            and numerator != denominator
        )
        if not order_declared:
            order_errors.append("evaluation_order_not_declared")
        for record in ratio_records:
            a = record.get("depth_a") or {}
            b = record.get("depth_b") or {}
            ea, eb = a.get("endpoints"), b.get("endpoints")
            if not ea or not eb:
                missing_geometry_records.append(record.get("record"))
                continue
            if not a.get("position_compatible") or not b.get("position_compatible"):
                incompatible_position_records.append(record.get("record"))
            if order_declared and (
                record.get("numerator_center_um") != numerator
                or record.get("denominator_center_um") != denominator
            ):
                order_errors.append(record.get("record"))
            overlap = min(ea[1], eb[1]) - max(ea[0], eb[0])
            if overlap > 0:
                overlap_records.append({"record": record.get("record"), "overlap_um": overlap})
        if overlap_records or incompatible_position_records:
            ratio_status = "violated"
            ratio_state = "continuum_overlap_requires_independent_geometry" if overlap_records else "component_position_compatibility_not_satisfied"
        elif not ratio_records or missing_geometry_records or order_errors:
            ratio_status = "evidence_missing"
            ratio_state = "ratio_component_geometry_or_order_missing"
        else:
            ratio_status = "satisfied"
            ratio_state = "same_record_scalar_geometry_order_and_component_positions_verified"
        missing_ratio = []
        if not ratio_records or missing_geometry_records:
            missing_ratio.append("independent_component_continuum_geometry")
        if order_errors:
            missing_ratio.append("numerator_denominator_order")
        add(
            "ratio_artifact_control",
            status=ratio_status,
            state=ratio_state,
            overlap_records=overlap_records,
            unstable_records=incompatible_position_records,
            incompatible_position_records=incompatible_position_records,
            missing_geometry_records=missing_geometry_records,
            order_errors=order_errors,
            numerator_denominator_order=copy.deepcopy(order) if order else None,
            satisfied_evidence=["same_record_components", "continuum_endpoints", "component_position_compatibility", "numerator_denominator_order"] if ratio_status == "satisfied" else [],
            missing_evidence=missing_ratio,
            user_suppliable_evidence=["independent_component_continuum_geometry", "numerator_denominator_order"],
            resolution_actions=[] if ratio_status == "satisfied" else ["Re-evaluate ratio components with explicit numerator/denominator order and non-overlapping, position-compatible continuum intervals before accepting the scalar ratio."],
            evidence_scope="same_record_scalar_continuum_geometry_only",
            state_binding=True,
            ratio_domain="scalar_band_depth_ratio",
            H_state="not_independently_evaluated",
            unresolved_H_evidence=["mechanism_review"],
            mechanism_review_performed=False,
            wavelength_shift_residual_evaluated=False,
            Clark_wavelength_stability_claimed=False,
            scalar_continuum_geometry_evaluated=bool(ratio_records and not missing_geometry_records),
        )

    triggered_ids = {item["rule_id"] for item in triggered}
    registry_required_evidence = sorted({
        evidence
        for rule in registry["rules"] if rule["id"] in triggered_ids
        for evidence in rule["required_evidence"]
    })
    required_evidence = sorted({
        evidence for item in triggered for evidence in item["missing_evidence"]
    })
    satisfied_evidence = sorted({
        evidence for item in triggered for evidence in item["satisfied_evidence"]
    })
    user_suppliable_evidence = sorted({
        evidence for item in triggered for evidence in item["user_suppliable_evidence"]
    })
    resolution_actions = {
        item["rule_id"]: item["resolution_actions"]
        for item in triggered if item["resolution_actions"]
    }
    def aggregate(states):
        if "violated" in states:
            return "violated"
        if "evidence_missing" in states:
            return "evidence_missing"
        if "satisfied" in states:
            return "satisfied"
        return "not_applicable"

    guard_state = aggregate(guard_states)
    scope_guard_state = aggregate(scope_guard_states)
    return {
        "schema": "clark-inference-guards/1.1",
        "entry": sample["entry"],
        "uid": feature["uid"],
        "rule_ids": [item["rule_id"] for item in triggered],
        "guards": triggered,
        "guard_state": guard_state,
        "scope_guard_state": scope_guard_state,
        "guard_state_scope": "state_binding_guards_only",
        "guard_execution": "binding_preconditions_typed_targets_and_expert_scope_separation",
        "required_evidence": required_evidence,
        "satisfied_evidence": satisfied_evidence,
        "user_suppliable_evidence": user_suppliable_evidence,
        "resolution_actions": resolution_actions,
        "registry_required_evidence": registry_required_evidence,
        "new_adjudication_required": False,
        "mineral_attribution_proven": False,
        "writeback_eligible": False,
        "boundary": "Measured spectral checks are distinguished from expert-prior scope rules. Neither proves mineral identity or changes the expert-reviewed library.",
    }


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    registry = load_registry(args.registry)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    summary = {
        "schema": "clark-spectral-rule-summary/1.0",
        "rule_count": len(registry["rules"]),
        "rule_ids": [rule["id"] for rule in registry["rules"]],
        "writeback_eligible_objects": 0,
        "new_adjudication_required": False,
        "boundary": "Clark rules constrain inference but do not prove mineral identity or replace expert-reviewed cards.",
    }
    (out / "rules.json").write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
