#!/usr/bin/env python3
"""Hunt 1977 physical-origin rules as ordered, candidate-only H evaluation.

This module combines typed observations. It does not calculate band geometry,
identify minerals, or write to the main library. The proposition engine supplies
same-record observations; diagnostic_decision applies the ordered stages.
"""
import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path

import diagnostic_decision as DD
import physical_guards as PG

ROOT = Path(__file__).resolve().parent
DEFAULT_REGISTRY = ROOT / "hunt_rules.json"
SCHEMA = "hunt-inference-guards/1.1"
WATER_RULE_IDS = {"molecular_water_H2O", "hydroxyl_only_without_qualified_water"}


def _finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _positive_number(value):
    return _finite_number(value) and value > 0


def _validate_component(rule_id, component):
    kind = component.get("type")
    if kind not in {"presence", "qualified_non_detection", "edge"}:
        raise ValueError(f"{rule_id}/{component.get('id')}: unsupported component type")
    if kind == "edge":
        if not _finite_number(component.get("center_um")):
            raise ValueError(f"{rule_id}/{component['id']}: edge center_um must be finite")
        interval = component.get("interval_um")
        if not isinstance(interval, list) or len(interval) != 2 or not all(_finite_number(value) for value in interval) or interval[0] >= interval[1]:
            raise ValueError(f"{rule_id}/{component['id']}: edge interval_um must contain two increasing finite numbers")
        if component.get("expected_direction") not in {"rising", "falling"}:
            raise ValueError(f"{rule_id}/{component['id']}: expected_direction must be rising or falling")
        return
    if not _finite_number(component.get("center_um")):
        if component.get("alternatives") and kind == "presence":
            return
        raise ValueError(f"{rule_id}/{component['id']}: center_um must be finite")
    for key in ("half_window_um", "center_tolerance_um"):
        if key in component and not _positive_number(component[key]):
            raise ValueError(f"{rule_id}/{component['id']}: {key} must be positive and finite")


@lru_cache(maxsize=16)
def _load_registry_cached(path_string, modified_ns, size):
    del modified_ns, size  # cache identity only; content is read for each new path+mtime+size key
    path = Path(path_string)
    registry = json.loads(path.read_text(encoding="utf-8"))
    if registry.get("schema") != "hunt-physical-origin-rules/1.0":
        raise ValueError("unsupported Hunt rule schema")
    contract = registry.get("evaluation_contract") or {}
    if contract.get("writeback_eligible") is not False:
        raise ValueError("Hunt rules cannot enable writeback")
    for key in ("default_half_window_um", "default_center_tolerance_um", "trigger_tolerance_um"):
        if not _positive_number(contract.get(key)):
            raise ValueError(f"evaluation_contract.{key} must be positive and finite")
    precedence = contract.get("guard_precedence")
    if sorted(precedence or []) != sorted(DD.STATES):
        raise ValueError("guard_precedence must contain each guard state exactly once")
    process_classes = registry.get("process_classes")
    if not isinstance(process_classes, list) or not process_classes:
        raise ValueError("Hunt process_classes must be declared")
    process_ids = {item.get("id") for item in process_classes}
    if None in process_ids or len(process_ids) != len(process_classes):
        raise ValueError("Hunt process class IDs must be nonempty and unique")
    if not isinstance(registry.get("global_guards"), list) or not isinstance(registry.get("candidate_only_processes_requiring_additional_evidence"), list):
        raise ValueError("Hunt global guards and candidate-only processes must be explicit lists")
    ids = []
    for rule in registry.get("rules") or []:
        required = {"id", "carrier", "process", "source", "trigger", "components", "forbidden_inference", "writeback_eligible"}
        missing = required - rule.keys()
        if missing:
            raise ValueError(f"incomplete Hunt rule {rule.get('id')}: {sorted(missing)}")
        if rule["writeback_eligible"] is not False:
            raise ValueError("Hunt rules cannot enable writeback")
        if rule["process"] not in process_ids:
            raise ValueError(f"{rule['id']}: undeclared Hunt process {rule['process']}")
        if "weak_depth_max" in rule and not _positive_number(rule["weak_depth_max"]):
            raise ValueError(f"{rule['id']}: weak_depth_max must be positive and finite")
        trigger = rule["trigger"]
        wavelengths = trigger.get("wavelengths")
        if not isinstance(wavelengths, list) or not wavelengths or not all(_finite_number(value) for value in wavelengths):
            raise ValueError(f"{rule['id']}: trigger.wavelengths must be a nonempty list of finite numbers")
        if "tolerance_um" in trigger and not _positive_number(trigger["tolerance_um"]):
            raise ValueError(f"{rule['id']}: trigger.tolerance_um must be positive and finite")
        if not rule["components"]:
            raise ValueError(f"{rule['id']}: at least one component is required")
        seen = set()
        for component in rule["components"]:
            if not component.get("id") or component["id"] in seen:
                raise ValueError(f"{rule['id']}: component IDs must be nonempty and unique")
            seen.add(component["id"])
            _validate_component(rule["id"], component)
            if "alternatives" in component and not component["alternatives"]:
                raise ValueError(f"{rule['id']}/{component['id']}: alternatives must be nonempty when declared")
            for alternative in component.get("alternatives") or []:
                _validate_component(rule["id"], dict(component, alternatives=None, **alternative))
        ids.append(rule["id"])
    if not ids or len(ids) != len(set(ids)):
        raise ValueError("Hunt rule IDs must be nonempty and unique")
    registry["_registry_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return registry


def load_registry(path=DEFAULT_REGISTRY):
    path = Path(path).resolve()
    stat = path.stat()
    return _load_registry_cached(str(path), stat.st_mtime_ns, stat.st_size)



def triggered_rules(packet, registry=None):
    """Select candidates by declared target windows, never by mineral name."""
    registry = registry or load_registry()
    target = (packet.get("source_proposition") or {}).get("target") or {}
    wavelength = target.get("wavelength")
    if not _positive_number(wavelength):
        return []
    contract = registry["evaluation_contract"]
    selected = []
    for rule in registry["rules"]:
        trigger = rule["trigger"]
        tolerance = trigger.get("tolerance_um", contract["trigger_tolerance_um"])
        if any(abs(wavelength - center) <= tolerance for center in trigger["wavelengths"]):
            selected.append(rule)
    return selected


def band_observation(result, kind="presence", weak_depth_max=None):
    """Map anchored geometry with explicit availability and qualified negatives."""
    status = result.get("status")
    compatible = result.get("position_compatible") is True
    qualified_non_detection = (
        status == "noise_level" and compatible
        and result.get("geometry_status_before_noise") == "ok"
    )
    availability = result.get("diagnostic_availability")
    unavailable = bool(
        not result
        or (availability and str(availability).startswith("not_testable_"))
        or status in {"no_spectrum_coverage", "insufficient_contiguous_coverage", "not_testable_channel_gap", "not_testable_no_spectrum_coverage", "not_testable_contiguous_interval"}
    )
    detail = {
        "coverage": not unavailable,
        "diagnostic_availability": availability,
        "measured_state": status,
        "band_pos": result.get("band_pos"),
        "raw_band_pos": result.get("raw_band_pos"),
        "depth": result.get("depth"),
        "record": result.get("record"),
        "sensor": result.get("sensor"),
        "measurement": result.get("measurement"),
        "qualified_non_detection": qualified_non_detection,
    }
    if kind not in {"presence", "qualified_non_detection"}:
        raise ValueError(f"unsupported band observation kind: {kind}")
    if unavailable:
        return DD.observation("evidence_missing", **dict(detail, qualified_non_detection=False))
    if kind == "presence":
        if status == "ok" and compatible:
            if weak_depth_max is not None and (not _finite_number(result.get("depth")) or result["depth"] > weak_depth_max):
                state = "violated"
                detail["reason"] = "weak_depth_constraint_violated"
                detail["weak_depth_max"] = weak_depth_max
            else:
                state = "satisfied"
        elif qualified_non_detection:
            state = "violated"
            detail["reason"] = "qualified_non_detection_contradicts_required_presence"
        else:
            state = "evidence_missing"
    elif kind == "qualified_non_detection":
        if status == "ok" and compatible:
            state = "violated"
            detail["reason"] = "detected_band_contradicts_required_non_detection"
        elif qualified_non_detection:
            state = "satisfied"
        else:
            state = "evidence_missing"
    return DD.observation(state, **detail)


def edge_observation(result, expected_direction):
    """Map one evaluate_edge record to a directional diagnostic observation."""
    status = result.get("status")
    direction = result.get("observed_direction")
    availability = result.get("diagnostic_availability")
    coverage = bool(result) and not (
        (availability and str(availability).startswith("not_testable_"))
        or status in {"insufficient_edge_or_plateau_coverage", "no_spectrum_coverage", "not_testable_no_spectrum_coverage", "not_testable_channel_gap", "not_testable_contiguous_interval"}
    )
    detail = {
        "coverage": coverage,
        "diagnostic_availability": availability,
        "measured_state": status,
        "observed_direction": direction,
        "expected_direction": expected_direction,
        "max_slope_wavelength": result.get("max_slope_wavelength"),
        "delta_reflectance": result.get("delta_reflectance"),
        "record": result.get("record"),
        "sensor": result.get("sensor"),
        "measurement": result.get("measurement"),
    }
    if not coverage or result.get("observation_qualified") is not True:
        state = "evidence_missing"
    elif direction == expected_direction:
        state = "satisfied"
    else:
        state = "violated"
        detail["reason"] = "qualified_edge_direction_contradicts_expected_transition"
    return DD.observation(state, **detail)


def alternatives_observation(alternatives):
    """Collapse presence alternatives without discarding their individual traces."""
    alternatives = list(alternatives)
    if not alternatives:
        return DD.observation("evidence_missing", coverage=False, resolution="alternative_observation_not_supplied")
    if any(item["state"] == "satisfied" for item in alternatives):
        state = "satisfied"
    elif all(item["state"] == "violated" for item in alternatives):
        state = "violated"
    else:
        state = "evidence_missing"
    return DD.observation(
        state,
        coverage=any(item.get("coverage") for item in alternatives),
        alternatives=alternatives,
        selection="any_satisfied_alternative",
    )


def water_pair_observations(rule, pair_records):
    """Reuse Clark's same-record water-pair results for both Hunt water rules."""
    output = {}
    for pair in pair_records:
        components = pair.get("components") or {}
        observations = {}
        for component in rule["components"]:
            center = component.get("center_um")
            key = str(center)
            measured = components.get(key) or {}
            observations[component["id"]] = band_observation(measured, kind=component["type"])
        output[pair["record"]] = observations
    return output


def _record_evaluation(rule, record, component_observations):
    stages = []
    for component in rule["components"]:
        stages.append({
            "observation": component["id"],
            "required": True,
            "role": "diagnostic",
            "source": rule["source"],
        })
    diagnostic_rule = {
        "id": rule["id"],
        "H_candidate": f"{rule['carrier']}:{rule['process']}" + (f":{rule['site']}" if rule.get("site") else ""),
        "source": rule["source"],
        "ordered_stages": stages,
        "writeback_eligible": False,
    }
    result = DD.evaluate_rule(diagnostic_rule, component_observations)
    trace_by_id = {row["observation"]: row for row in result["ordered_trace"]}
    result["record"] = record
    result["coverage_complete"] = all(
        bool((component_observations.get(component["id"]) or {}).get("coverage"))
        for component in rule["components"]
    )
    result["availability_complete"] = result["coverage_complete"] and all(
        not str((component_observations.get(component["id"]) or {}).get("diagnostic_availability") or "").startswith("not_testable_")
        for component in rule["components"]
    )
    result["B_availability_state"] = "satisfied" if result["availability_complete"] else "evidence_missing"
    result["satisfied_components"] = [
        component["id"] for component in rule["components"]
        if trace_by_id[component["id"]]["state"] == "satisfied"
    ]
    result["missing_components"] = [
        component["id"] for component in rule["components"]
        if trace_by_id[component["id"]]["state"] == "evidence_missing"
    ]
    result["violated_components"] = [
        component["id"] for component in rule["components"]
        if trace_by_id[component["id"]]["state"] == "violated"
    ]
    result["trace_by_id"] = trace_by_id
    return result


def _aggregate_rule(rule, record_evaluations):
    supported = [row for row in record_evaluations if row["state"] == "candidate_supported_not_confirmed"]
    contradicted = [row for row in record_evaluations if row["state"] == "contradicted"]
    not_applicable = record_evaluations and all(row["state"] == "not_applicable" for row in record_evaluations)
    manual = list(rule.get("manual_evidence_required") or [])
    if any(row.get("B_availability_state") == "satisfied" for row in record_evaluations):
        guard = "satisfied"
    elif not_applicable:
        guard = "not_applicable"
    else:
        guard = "evidence_missing"
    if not_applicable:
        state = "not_applicable"
    elif supported and manual:
        state = "evidence_missing_manual_shape_or_site"
    elif supported and rule.get("weak_only") and rule.get("weak_depth_max") is None:
        state = "evidence_missing_weakness_definition"
    elif contradicted:
        state = "unresolved_competing_record_states" if supported else "contradicted_on_qualified_record"
    elif supported:
        state = "weak_candidate_supported_not_confirmed" if rule.get("weak_only") else "candidate_supported_not_confirmed"
    else:
        satisfied = [row for row in record_evaluations if row["satisfied_components"]]
        coverage = [row for row in record_evaluations if row["coverage_complete"]]
        if satisfied and not coverage:
            state = "partial_support_coverage_incomplete"
        elif satisfied:
            state = "partial_support_group_incomplete"
        elif not coverage:
            state = "evidence_missing_coverage"
        elif record_evaluations:
            state = "unresolved_required_evidence_missing"
        else:
            state = "unresolved_no_record_observations"
    return state, guard


def water_guard_not_applicable(clark_context):
    """Prevent Hunt water candidates from bypassing Clark observing-condition N/A."""
    for guard in (clark_context or {}).get("guards") or []:
        if guard.get("rule_id") == "water_hydroxyl_pair" and guard.get("status") == "not_applicable":
            detail = {
                "state": guard.get("state"),
                "source": guard.get("source"),
                "missing_evidence": list(guard.get("missing_evidence") or []),
                "resolution_actions": list(guard.get("resolution_actions") or []),
            }
            return {rule_id: dict(detail) for rule_id in sorted(WATER_RULE_IDS)}
    return {}


def _component_centers(component):
    if component.get("center_um") is not None:
        return [component["center_um"]]
    centers = []
    for alternative in component.get("alternatives") or []:
        centers.extend(_component_centers(alternative))
    return centers


def measurement_scope(rule, metadata):
    """Apply rule-specific blocking M prerequisites before H aggregation."""
    metadata = metadata or {}
    missing = []
    reviews = []
    status = "satisfied"
    for component in rule["components"]:
        for center in _component_centers(component):
            observing = PG.observing_condition(center, metadata)
            reference = PG.reference_standard(center, metadata)
            wavelength = PG.wavelength_axis(center, metadata)
            reviews.append({"center_um": center, "observing": observing, "white_reference": reference,
                            "wavelength_axis_status": wavelength["status"]})
            if observing.get("status") not in {"not_applicable", "satisfied"}:
                if observing.get("diagnostic_availability") == "not_testable_atmospheric_window" and metadata.get("acquisition_context") in PG.EARTH_REMOTE:
                    status = "not_applicable"
                elif status != "not_applicable":
                    status = "evidence_missing"
                missing.extend(observing.get("missing_evidence") or ["acquisition_context"])
            if reference.get("status") not in {"not_applicable", "satisfied"}:
                if status != "not_applicable":
                    status = "evidence_missing"
                missing.extend(reference.get("missing_evidence") or ["structured_white_standard_correction"])
    return {
        "status": status,
        "state": "rule_measurement_prerequisites_satisfied" if status == "satisfied" else "rule_measurement_prerequisites_not_applicable" if status == "not_applicable" else "rule_measurement_prerequisites_missing",
        "missing_evidence": sorted(set(missing)),
        "component_reviews": reviews,
        "wavelength_axis_review_required": any(row["wavelength_axis_status"] != "satisfied" for row in reviews),
        "blocking_scope": "atmosphere_sensitive_components_and_longwave_white_reference_residuals",
        "H_state": "not_independently_evaluated",
    }


def _combine_guard_states(states, precedence):
    states = set(states)
    for state in precedence:
        if state in states:
            return state
    return "not_applicable"


def evaluate_hunt_context(sample, feature, packet, observations, registry=None, rules=None, not_applicable_rules=None, measurement_metadata=None, polarity="present", feature_status=None, declared_record=None):
    """Combine same-record B observations with explicit M and H state axes."""
    registry = registry or load_registry()
    rules = triggered_rules(packet, registry) if rules is None else list(rules)
    not_applicable_rules = not_applicable_rules or {}
    metadata = measurement_metadata or {}
    # The public evaluator is also used without the proposition engine.
    declared_record = declared_record or (feature.get("source") or {}).get("record")
    polarity = feature.get("polarity") if feature.get("polarity") == "absent" else polarity
    feature_status = feature_status or feature.get("status")
    candidates = []

    def base(rule):
        return {
            "rule_id": rule["id"],
            "H_candidate": f"{rule['carrier']}:{rule['process']}" + (f":{rule['site']}" if rule.get("site") else ""),
            "carrier": rule["carrier"], "process": rule["process"], "site": rule.get("site"),
            "site_evidence_state": "source_declared_not_independently_verified" if rule.get("site") else "not_applicable",
            "source": rule["source"], "manual_evidence_required": list(rule.get("manual_evidence_required") or []),
            "manual_evidence_interface": "not_implemented" if rule.get("manual_evidence_required") else "not_applicable",
            "competing_explanations": list(rule.get("competing_explanations") or []),
            "forbidden_inference": rule["forbidden_inference"],
            "H_state": "candidate_not_independently_confirmed",
            "majority_vote_used": False, "score_computed": False,
            "mineral_attribution_proven": False, "writeback_eligible": False,
            "feature_row_is_independent_evidence": False,
        }

    for rule in rules:
        scope = None
        reason = None
        if polarity == "absent":
            scope = {"status": "not_applicable", "state": "absent_polarity_does_not_execute_presence_rules", "missing_evidence": []}
        elif feature_status == "excluded_sample":
            scope = {"status": "not_applicable", "state": "excluded_sample_not_evaluated", "missing_evidence": []}
        elif rule["id"] in not_applicable_rules:
            scope = {"status": "not_applicable", "state": "clark_observing_condition_not_applicable", "missing_evidence": []}
            reason = not_applicable_rules[rule["id"]]
        else:
            scope = measurement_scope(rule, metadata)
        by_record = (observations or {}).get(rule["id"], {})
        if scope["status"] == "satisfied" and declared_record and declared_record not in by_record:
            scope = {"status": "evidence_missing", "state": "declared_source_record_not_available_for_rule", "missing_evidence": ["declared_source_record"]}
        if declared_record and declared_record in by_record:
            by_record = {declared_record: by_record[declared_record]}
        if scope["status"] != "satisfied":
            state = "not_applicable" if scope["status"] == "not_applicable" else "evidence_missing_measurement_preconditions"
            candidates.append(dict(
                base(rule), state=state, H_candidate_state=state,
                guard_state=scope["status"], B_availability_state=scope["status"],
                reason=reason or scope["state"], measurement_scope=scope,
                records=[], compatible_records=[], geometry_compatible_records=[], contradicted_records=[],
                declared_record=declared_record,
            ))
            continue
        record_evaluations = [_record_evaluation(rule, record, by_record.get(record, {})) for record in sorted(by_record)]
        state, guard = _aggregate_rule(rule, record_evaluations)
        supported_states = {"candidate_supported_not_confirmed", "weak_candidate_supported_not_confirmed"}
        broad = (rule["trigger"].get("tolerance_um", 0) >= 0.3 or any(
            component.get("center_tolerance_um", 0) >= 0.3
            for component in rule["components"]
        ))
        candidates.append(dict(
            base(rule), state=state, H_candidate_state=state,
            guard_state=guard, B_availability_state=guard,
            measurement_scope=scope, records=record_evaluations,
            compatible_records=[row["record"] for row in record_evaluations if state in supported_states and row["state"] == "candidate_supported_not_confirmed"],
            geometry_compatible_records=[row["record"] for row in record_evaluations if row["state"] == "candidate_supported_not_confirmed"],
            contradicted_records=[row["record"] for row in record_evaluations if row["state"] == "contradicted"],
            declared_record=declared_record,
            specificity_review_required=broad,
            specificity_state="broad_window_non_unique_candidate" if broad else "declared_rule_window",
            weakness_definition_state="missing" if rule.get("weak_only") and rule.get("weak_depth_max") is None else "declared" if rule.get("weak_only") else "not_applicable",
        ))

    by_id = {candidate["rule_id"]: candidate for candidate in candidates}
    al, mg = by_id.get("AlOH_combination_pair"), by_id.get("MgOH_combination_pair")
    dual_records = set()
    if al and mg and al["state"] == mg["state"] == "candidate_supported_not_confirmed":
        dual_records = set(al["compatible_records"]) & set(mg["compatible_records"])
        if dual_records:
            for candidate in (al, mg):
                candidate["state"] = candidate["H_candidate_state"] = "unresolved_competing_mechanisms"
                candidate["competing_mechanism_records"] = sorted(dual_records)
                # Raw shape compatibility remains available in geometry_compatible_records.
                candidate["compatible_records"] = []
                candidate["competition_resolution"] = "no_winner_selected_requires_expert_review"
    guard_state = _combine_guard_states(
        [candidate["guard_state"] for candidate in candidates],
        ["violated", "evidence_missing", "satisfied", "not_applicable"],
    )
    supported = [candidate for candidate in candidates if candidate["state"] in {"candidate_supported_not_confirmed", "weak_candidate_supported_not_confirmed"}]
    contradicted = [candidate for candidate in candidates if candidate["state"] == "contradicted_on_qualified_record"]
    if dual_records:
        hypothesis_state = "unresolved_competing_mechanisms"
        competition_state = "dual_support_requires_review"
    elif supported:
        hypothesis_state = "candidate_supported_not_confirmed"
        competition_state = "competing_hypothesis_contradictions_present" if contradicted else "not_detected"
    elif candidates and all(candidate["state"] == "not_applicable" for candidate in candidates):
        hypothesis_state = "not_applicable"
        competition_state = "not_applicable"
    elif contradicted and len(contradicted) == len(candidates):
        hypothesis_state = "contradicted_on_qualified_record"
        competition_state = "competing_hypothesis_contradictions_present"
    else:
        hypothesis_state = "unresolved_required_evidence_missing"
        competition_state = "competing_hypothesis_contradictions_present" if contradicted else "not_detected"
    identity = dict(packet.get("identity") or {})
    identity.setdefault("entry", sample.get("entry"))
    identity.setdefault("uid", feature.get("uid"))
    return {
        "schema": SCHEMA, "identity": identity, "registry_sha256": registry["_registry_sha256"],
        "rule_ids": [rule["id"] for rule in rules], "candidates": candidates,
        "guard_state": guard_state,
        "guard_state_semantics": "B_observation_availability_only_not_H_support_or_competition",
        "hypothesis_state": hypothesis_state, "competition_state": competition_state,
        "declared_record": declared_record,
        "aggregation_scope": "feature_attached_candidate_rows_not_independent_evidence",
        "unique_record_aggregation_required": True,
        "global_guards": [dict(guard, execution_state="hardcoded_boundary_or_geometry_contract") for guard in registry["global_guards"]],
        "candidate_only_processes_requiring_additional_evidence": [dict(process, execution_state="not_implemented") for process in registry["candidate_only_processes_requiring_additional_evidence"]],
        "H_state": "not_independently_evaluated", "mechanism_attribution_proven": False,
        "mineral_attribution_proven": False, "composition_inversion_performed": False,
        "abundance_estimated": False, "physical_absence_proven": False,
        "independent_validation": False, "automatic_writeback": False, "writeback_eligible": False,
        "boundary": "B availability, H candidate state and competition are separate. Same-record candidates remain non-independent and never prove physical absence.",
    }
