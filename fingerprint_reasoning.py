#!/usr/bin/env python3
"""Same-record stored-fingerprint combination through diagnostic decisions.

Rules address fingerprints by ``(entry, uid)``. Required and optional members
are combined only on the same target record. Complete compatible groups support
candidates without confirming them; missing members remain unresolved and
qualified conflicts cannot be rescued by another record or supporting evidence.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import diagnostic_decision as DD
import fingerprint_match as FM
import fingerprint_knowledge_graph as FKG
import composite_reasoning as CMP
import saturation_peak_reasoning as SP
import relation_contracts as REL

SCHEMA = "fingerprint-combination-reasoning/1.3"


def validate_rule(rule):
    required = {"id", "H_candidate", "source", "required_uids", "writeback_eligible"}
    missing = required - rule.keys()
    if missing:
        raise ValueError(f"incomplete fingerprint rule {rule.get('id')}: {sorted(missing)}")
    if rule["writeback_eligible"] is not False:
        raise ValueError("fingerprint reasoning rules cannot enable writeback")
    if not isinstance(rule["id"], str) or not rule["id"]:
        raise ValueError("rule id must be a nonempty string")
    required_uids = rule["required_uids"]
    if not isinstance(required_uids, list) or not required_uids or not all(isinstance(uid, str) and uid for uid in required_uids):
        raise ValueError(f"{rule['id']}: required_uids must be a nonempty string list")
    optional_uids = rule.get("optional_uids") or []
    if not isinstance(optional_uids, list) or not all(isinstance(uid, str) and uid for uid in optional_uids):
        raise ValueError(f"{rule['id']}: optional_uids must be a string list")
    if len(required_uids) != len(set(required_uids)) or len(optional_uids) != len(set(optional_uids)):
        raise ValueError(f"{rule['id']}: duplicate fingerprint UID")
    if set(required_uids) & set(optional_uids):
        raise ValueError(f"{rule['id']}: required and optional UIDs overlap")
    for key in ("required_external_evidence", "optional_external_evidence"):
        values = rule.get(key) or []
        if not isinstance(values, list) or not all(isinstance(value, str) and value for value in values):
            raise ValueError(f"{rule['id']}: {key} must be a string list")
        if len(values) != len(set(values)):
            raise ValueError(f"{rule['id']}: duplicate external evidence key in {key}")
    if set(rule.get("required_external_evidence") or []) & set(rule.get("optional_external_evidence") or []):
        raise ValueError(f"{rule['id']}: required and optional external evidence keys overlap")
    seen_groups = set()
    seen_group_uids = set()
    known_uids = set(required_uids) | set(optional_uids)
    for group in rule.get("evidence_groups") or []:
        group_id = group.get("id")
        group_uids = group.get("uids")
        if not group_id or group_id in seen_groups:
            raise ValueError(f"{rule['id']}: evidence-group IDs must be nonempty and unique")
        if not isinstance(group_uids, list) or not group_uids or not all(uid in known_uids for uid in group_uids):
            raise ValueError(f"{rule['id']}/{group_id}: evidence-group UIDs must reference declared rule members")
        if seen_group_uids & set(group_uids) or len(group_uids) != len(set(group_uids)):
            raise ValueError(f"{rule['id']}/{group_id}: evidence-group membership must not overlap or duplicate")
        seen_groups.add(group_id)
        seen_group_uids.update(group_uids)
    seen_hunt = set()
    for requirement in rule.get("hunt_requirements") or []:
        uid, hunt_rule = requirement.get("uid"), requirement.get("rule_id")
        if uid not in known_uids or not isinstance(hunt_rule, str) or not hunt_rule:
            raise ValueError(f"{rule['id']}: hunt_requirements must reference declared UIDs and nonempty Hunt rule IDs")
        if (uid, hunt_rule) in seen_hunt:
            raise ValueError(f"{rule['id']}: duplicate Hunt requirement {uid}/{hunt_rule}")
        if not isinstance(requirement.get("required", True), bool):
            raise ValueError(f"{rule['id']}: Hunt requirement required flag must be Boolean")
        seen_hunt.add((uid, hunt_rule))
    CMP.validate_composite_contracts(rule)
    SP.validate_saturation_peak_contracts(rule)
    return rule


def _fingerprint_result(result):
    if result.get("schema") == FM.SCHEMA:
        return result
    evaluation = result.get("evaluation") or {}
    if evaluation.get("schema") == FM.SCHEMA:
        return evaluation
    raise ValueError("expected a fingerprint-match evaluation or proposition-engine result")


def _rule_stages(rule):
    stages = [
        {"observation": f"fingerprint:{uid}", "required": True, "role": "required_stored_fingerprint", "source": rule["source"]}
        for uid in rule["required_uids"]
    ]
    stages.extend(
        {"observation": f"fingerprint:{uid}", "required": False, "role": "supporting_stored_fingerprint", "source": rule["source"]}
        for uid in rule.get("optional_uids") or []
    )
    stages.extend(
        {"observation": f"external:{key}", "required": True, "role": "required_external_evidence", "source": rule["source"]}
        for key in rule.get("required_external_evidence") or []
    )
    stages.extend(
        {"observation": f"external:{key}", "required": False, "role": "supporting_external_evidence", "source": rule["source"]}
        for key in rule.get("optional_external_evidence") or []
    )
    stages.extend(
        {
            "observation": f"hunt:{requirement['uid']}:{requirement['rule_id']}",
            "required": requirement.get("required", True),
            "role": "required_same_record_Hunt_group" if requirement.get("required", True) else "supporting_same_record_Hunt_group",
            "source": rule["source"],
        }
        for requirement in rule.get("hunt_requirements") or []
    )
    stages.extend(CMP.composite_stages(rule))
    stages.extend(SP.saturation_peak_stages(rule))
    return stages


def _hypothesis_contract(rule):
    """Declare how context, candidate registration and ordered execution differ."""
    return {
        "schema": "fingerprint-executable-hypothesis-contract/1.0",
        "proposal_authority": "explicit_rule_registry",
        "source_network_role": "read_only_provenance_and_mechanism_context",
        "source_network_selects_candidates": False,
        "source_network_adds_support": False,
        "qualified_relation_coherence_strengthens_support": True,
        "relation_coherence_is_statistical_confidence": False,
        "relation_coherence_is_independent_evidence": False,
        "relation_coherence_changes_candidate_state": False,
        "composite_parent_component_independence": False,
        "nominal_component_positions_are_target_measurements": False,
        "relative_shoulder_strength_is_structural_crystallinity": False,
        "masked_component_is_physical_absence": False,
        "masking_causality_proven": False,
        "doublet_membership_proves_phase": False,
        "doublet_membership_is_automatic_shoulder_inference": False,
        "absorption_saturation_is_detector_saturation": False,
        "reflectance_peak_is_absorption_minimum": False,
        "saturation_peak_position_compatibility_proves_causality": False,
        "candidate_ranking_performed": False,
        "execution_semantics": "all_declared_stages_recorded_then_deterministic_state_precedence",
        "ordered_observations": [stage["observation"] for stage in _rule_stages(rule)],
        "outside_registry_hypotheses": "not_evaluated_not_disproven",
        "candidate_confirmation_allowed": False,
        "writeback_eligible": False,
    }


def _support_profile(rule, trace):
    """Describe compatible co-occurrence without converting counts to confidence."""
    required = list(rule["required_uids"])
    optional = list(rule.get("optional_uids") or [])
    uids = required + optional
    satisfied = {uid for uid in uids if trace[f"fingerprint:{uid}"]["state"] == "satisfied"}
    missing = {uid for uid in uids if trace[f"fingerprint:{uid}"]["state"] == "evidence_missing"}
    violated = {uid for uid in uids if trace[f"fingerprint:{uid}"]["state"] == "violated"}
    group_by_uid = {}
    for group in rule.get("evidence_groups") or []:
        for uid in group["uids"]:
            group_by_uid[uid] = group["id"]
    declared_groups = rule.get("evidence_groups") or []
    composite_contracts = rule.get("composite_contracts") or []
    composite_uid_set = set()
    for contract in composite_contracts:
        composite_uid_set.add(contract["parent_uid"])
        composite_uid_set.update(contract["component_roles"])
        masking = contract.get("masking") or {}
        if masking:
            composite_uid_set.update([masking["component_uid"], masking["masked_by_uid"]])
    composite_uids = sorted(composite_uid_set)
    compatible_declared_groups = sorted({
        group_by_uid[uid] for uid in satisfied if uid in group_by_uid
    })
    ungrouped_uids = sorted(uid for uid in satisfied if uid not in group_by_uid)
    return {
        "compatible_uids": sorted(satisfied),
        "compatible_fingerprint_count": len(satisfied),
        "required_compatible_count": len(satisfied & set(required)),
        "optional_compatible_count": len(satisfied & set(optional)),
        "missing_fingerprint_count": len(missing),
        "conflicting_fingerprint_count": len(violated),
        "compatible_evidence_group_count": len(compatible_declared_groups),
        "compatible_evidence_group_ids": compatible_declared_groups,
        "ungrouped_compatible_uids": ungrouped_uids,
        "composite_structured_uids": composite_uids,
        "composite_relation_count": len(composite_contracts),
        "parent_and_components_independent": False,
        "independence_adjusted_support_count": None,
        "evidence_grouping_status": "declared" if declared_groups else "not_declared_independence_unverified",
        "independent_evidence_established": False,
        "specificity_established": False,
        "support_rule": "additional_compatible_complementary_members_strengthen_support_but_count_is_not_probability; composite parent/components are nonindependent",
    }


def evaluate_rule(rule, feature_results, external_observations=None, component_positions=None, component_strengths=None, typed_observations=None, hunt_results=None):
    """Evaluate one declarative fingerprint rule independently on each record."""
    validate_rule(rule)
    results = {uid: _fingerprint_result(result) for uid, result in feature_results.items()}
    if not isinstance(component_positions, dict):
        component_positions = {}
    if not isinstance(component_strengths, dict):
        component_strengths = {}
    if not isinstance(typed_observations, dict):
        typed_observations = {}
    observations = {uid: FM.observations_by_record(result) for uid, result in results.items()}
    uids = list(rule["required_uids"]) + list(rule.get("optional_uids") or [])
    records = sorted({record for uid in uids for record in observations.get(uid, {})})
    external_observations = external_observations or {}
    diagnostic_rule = {
        "id": rule["id"],
        "H_candidate": rule["H_candidate"],
        "source": rule["source"],
        "ordered_stages": _rule_stages(rule),
        "writeback_eligible": False,
    }
    record_evaluations = []
    for record in records:
        supplied = {}
        for uid in uids:
            supplied[f"fingerprint:{uid}"] = observations.get(uid, {}).get(
                record,
                DD.observation("evidence_missing", record=record, resolution="fingerprint_observation_not_supplied"),
            )
        external = external_observations.get(record) or {}
        for key in list(rule.get("required_external_evidence") or []) + list(rule.get("optional_external_evidence") or []):
            supplied[f"external:{key}"] = external.get(key) or DD.observation(
                "evidence_missing", record=record, resolution="independent_external_evidence_not_supplied",
            )
        for requirement in rule.get("hunt_requirements") or []:
            uid, hunt_rule = requirement["uid"], requirement["rule_id"]
            supplied[f"hunt:{uid}:{hunt_rule}"] = DD.hunt_record_observation(
                (hunt_results or {}).get(uid), hunt_rule, record,
            )
        supplied.update(CMP.composite_observations(
            rule, record, supplied, (component_positions or {}).get(record) or {},
            (component_strengths or {}).get(record) or {},
        ))
        supplied.update(SP.saturation_peak_observations(
            rule, record, supplied, typed_observations.get(record) or {},
        ))
        result = DD.evaluate_rule(diagnostic_rule, supplied)
        trace = {row["observation"]: row for row in result["ordered_trace"]}
        satisfied = {uid for uid in uids if trace[f"fingerprint:{uid}"]["state"] == "satisfied"}
        source_profile = FKG.combination_profile(results, uids, satisfied)
        result.update({
            "record": record,
            "satisfied_uids": [uid for uid in uids if trace[f"fingerprint:{uid}"]["state"] == "satisfied"],
            "missing_uids": [uid for uid in uids if trace[f"fingerprint:{uid}"]["state"] == "evidence_missing"],
            "violated_uids": [uid for uid in uids if trace[f"fingerprint:{uid}"]["state"] == "violated"],
            "support_profile": _support_profile(rule, trace),
            "source_knowledge_profile": source_profile,
            "mechanistic_coherence": source_profile["mechanistic_coherence"],
            "composite_evaluations": [
                row for row in result["ordered_trace"]
                if row["observation"].startswith(CMP.OBSERVATION_PREFIX)
            ],
            "saturation_peak_evaluations": [
                row for row in result["ordered_trace"]
                if row["observation"].startswith(SP.OBSERVATION_PREFIX)
            ],
            "hunt_evaluations": [
                row for row in result["ordered_trace"] if row["observation"].startswith("hunt:")
            ],
        })
        record_evaluations.append(result)

    supported = [row for row in record_evaluations if row["state"] == "candidate_supported_not_confirmed"]
    contradicted = [row for row in record_evaluations if row["state"] == "contradicted"]
    competing = [row for row in record_evaluations if row["state"] == "unresolved_competing_evidence"]
    if supported and (contradicted or competing):
        state, guard = "unresolved_competing_record_states", "violated"
    elif contradicted:
        state, guard = "contradicted_on_qualified_record", "violated"
    elif supported:
        state, guard = "candidate_supported_not_confirmed", "satisfied"
    elif competing:
        state, guard = "unresolved_competing_evidence", "violated"
    elif record_evaluations:
        state, guard = "unresolved_required_evidence_missing", "evidence_missing"
    else:
        state, guard = "unresolved_no_record_observations", "evidence_missing"
    return {
        "schema": SCHEMA,
        "rule_id": rule["id"],
        "H_candidate": rule["H_candidate"],
        "source": rule["source"],
        "state": state,
        "guard_state": guard,
        "competing_explanations": list(rule.get("competing_explanations") or []),
        "forbidden_inference": rule.get("forbidden_inference"),
        "required_external_evidence": list(rule.get("required_external_evidence") or []),
        "optional_external_evidence": list(rule.get("optional_external_evidence") or []),
        "required_uids": list(rule["required_uids"]),
        "optional_uids": list(rule.get("optional_uids") or []),
        "evidence_groups": list(rule.get("evidence_groups") or []),
        "composite_contracts": list(rule.get("composite_contracts") or []),
        "saturation_peak_contracts": list(rule.get("saturation_peak_contracts") or []),
        "hunt_requirements": list(rule.get("hunt_requirements") or []),
        "typed_observations_required": bool(rule.get("saturation_peak_contracts")),
        "absorption_position_source": "same_record_typed_measurement_not_FM_nominal_position",
        "component_positions_required": bool(rule.get("composite_contracts")),
        "component_strengths_required": any(
            contract.get("relative_strength") is not None
            for contract in rule.get("composite_contracts") or []
        ),
        "composite_parent_component_independence": False,
        "nominal_positions_used_as_measurements": False,
        "support_policy": "compatible_complementary_members_add_ordered_support_without_numeric_confidence",
        "source_knowledge_policy": "source_mineral_and_mechanism_links_are_provenance_context_not_target_identity",
        "hypothesis_contract": _hypothesis_contract(rule),
        "records": record_evaluations,
        "compatible_records": [row["record"] for row in supported],
        "contradicted_records": [row["record"] for row in contradicted],
        "same_record_required": True,
        "majority_vote_used": False,
        "score_computed": False,
        "posterior_probability_computed": False,
        "H_state": "candidate_not_independently_confirmed",
        "mineral_attribution_proven": False,
        "saturation_peak_mechanism_causality_proven": False,
        "absorption_saturation_is_detector_saturation": False,
        "reflectance_peak_is_absorption_minimum": False,
        "independent_validation": False,
        "writeback_eligible": False,
    }


def evaluate_rule_set(rules, feature_results, external_observations=None, component_positions=None, component_strengths=None, typed_observations=None, hunt_results=None):
    """Evaluate an explicit rule set; duplicate or invalid rule IDs fail closed."""
    rules = list(rules)
    for rule in rules:
        validate_rule(rule)
    rule_ids = [rule["id"] for rule in rules]
    if len(rule_ids) != len(set(rule_ids)):
        duplicates = sorted({rule_id for rule_id in rule_ids if rule_ids.count(rule_id) > 1})
        raise ValueError(f"duplicate rule IDs must not overlap or vote twice: {duplicates}")
    evaluations = [
        evaluate_rule(
            rule, feature_results, external_observations=external_observations,
            component_positions=component_positions, component_strengths=component_strengths,
            typed_observations=typed_observations, hunt_results=hunt_results,
        )
        for rule in rules
    ]
    states = {}
    for row in evaluations:
        states[row["state"]] = states.get(row["state"], 0) + 1
    return {
        "evaluations": evaluations,
        "summary": {
            "schema": "fingerprint-combination-summary/1.0",
            "rules_evaluated": len(evaluations),
            "composite_contracts_evaluated": sum(len(row["composite_contracts"]) for row in evaluations),
            "relative_strength_metrics_evaluated": sum(
                contract.get("relative_strength") is not None
                for row in evaluations for contract in row["composite_contracts"]
            ),
            "relative_strength_is_structural_crystallinity": False,
            "masking_relations_evaluated": sum(
                contract.get("masking") is not None
                for row in evaluations for contract in row["composite_contracts"]
            ),
            "masked_components_physical_absence_proven": False,
            "masking_causality_proven": False,
            "doublet_relations_evaluated": sum(
                contract.get("doublet_members") is not None
                for row in evaluations for contract in row["composite_contracts"]
            ),
            "doublet_membership_proves_phase": False,
            "saturation_peak_contracts_evaluated": sum(len(row["saturation_peak_contracts"]) for row in evaluations),
            "hunt_requirements_evaluated": sum(len(row["hunt_requirements"]) for row in evaluations),
            "absorption_saturation_is_detector_saturation": False,
            "reflectance_peak_is_absorption_minimum": False,
            "saturation_peak_mechanism_causality_proven": False,
            "composite_parent_component_independence": False,
            "states": dict(sorted(states.items())),
            "candidate_rule_ids_for_review": [row["rule_id"] for row in evaluations if row["state"] == "candidate_supported_not_confirmed"],
            "confirmed_mineral_assignments": 0,
            "posterior_probabilities_computed": 0,
            "combination_policy": "same-record required/optional compatibility with support profiles; no count-based confidence",
            "source_knowledge_policy": "source mineral and mechanism links retained without target attribution or independence claims",
            "source_network_selects_candidates": False,
            "source_network_adds_support": False,
            "candidate_ranking_performed": False,
            "outside_registry_hypotheses": "not_evaluated_not_disproven",
            "majority_votes_used": 0,
            "independent_validation": False,
            "writeback_eligible_objects": 0,
        },
    }


def _merge_measurements(stored, supplied):
    """Merge explicit target measurements with stored card values, recording overrides."""
    merged = {record: dict(values) for record, values in stored.items()}
    overrides = []
    for record, values in (supplied or {}).items():
        for uid, value in values.items():
            if uid in merged.get(record, {}) and merged[record][uid] != value:
                overrides.append({"record": record, "uid": uid, "stored": merged[record][uid], "supplied": value})
            merged.setdefault(record, {})[uid] = value
    return merged, overrides


def evaluate_sample(sample, repository, rules, constraints_by_uid=None, measurement_metadata_by_uid=None, external_observations=None, component_positions=None, component_strengths=None, typed_observations=None, adjudication_context=None, use_card_relations=True):
    """Run the proposition engine in FM mode and consume its B observations as R.

    Error granularity matches SPE.evaluate_library's per-feature contract:
    card-compiled relation validation failures become relation_compilation_issues
    (unresolved, never negative evidence); per-UID evaluator failures are caught
    into summary.feature_errors and leave those UIDs as missing observations
    rather than aborting sibling UIDs. Explicit rule validation/duplicate-ID
    errors raise ValueError deliberately before partial results are returned.
    """
    import spectral_proposition_engine as SPE

    constraints_by_uid = constraints_by_uid or {}
    measurement_metadata_by_uid = measurement_metadata_by_uid or {}
    if not isinstance(component_positions, dict):
        component_positions = {}
    if not isinstance(component_strengths, dict):
        component_strengths = {}
    if not isinstance(typed_observations, dict):
        typed_observations = {}
    supplied_rules = list(rules) if rules is not None else []
    for rule in supplied_rules:
        validate_rule(rule)
    supplied_ids = [rule["id"] for rule in supplied_rules]
    if len(supplied_ids) != len(set(supplied_ids)):
        raise ValueError("explicit rule IDs must be unique and must not overlap (duplicate explicit rule ID)")
    relation_compilation = REL.compile_sample(sample) if use_card_relations else {
        "rules": [], "issues": [], "summary": {"relations_compiled": 0, "relations_unresolved": 0},
    }
    rules = supplied_rules + relation_compilation["rules"]
    rule_ids = [rule["id"] for rule in rules]
    if len(rule_ids) != len(set(rule_ids)):
        raise ValueError("explicit and card-compiled rule IDs must not overlap (rule IDs must be unique)")
    stored_positions, stored_strengths = (
        REL.measured_inputs(sample) if use_card_relations else ({}, {})
    )
    referenced_uids = sorted({
        uid for rule in rules
        for uid in list(rule["required_uids"]) + list(rule.get("optional_uids") or [])
    })
    stored_positions = {
        record: {uid: value for uid, value in values.items() if uid in referenced_uids}
        for record, values in stored_positions.items()
    }
    stored_strengths = {
        record: {uid: value for uid, value in values.items() if uid in referenced_uids}
        for record, values in stored_strengths.items()
    }
    stored_positions = {record: values for record, values in stored_positions.items() if values}
    stored_strengths = {record: values for record, values in stored_strengths.items() if values}
    component_positions, position_overrides = _merge_measurements(stored_positions, component_positions)
    component_strengths, strength_overrides = _merge_measurements(stored_strengths, component_strengths)
    features = {feature["uid"]: feature for feature in sample.get("features") or []}
    evaluations = []
    fingerprint_results = {}
    hunt_results = {}
    feature_errors = []
    for uid in referenced_uids:
        feature = features.get(uid)
        if feature is None:
            continue
        metadata = dict(measurement_metadata_by_uid.get(uid) or {})
        if uid in constraints_by_uid:
            metadata["fingerprint_constraints"] = constraints_by_uid[uid]
        try:
            result = SPE.evaluate_feature(
                sample, feature, repository,
                measurement_metadata=metadata,
                execution_override=FM.EXECUTION_TYPE,
                adjudication_context=adjudication_context,
            )
        except Exception as error:
            feature_errors.append({"uid": uid, "error": str(error), "error_type": type(error).__name__})
            continue
        evaluations.append(result)
        if result.get("hunt_context"):
            hunt_results[uid] = result["hunt_context"]
        if (result.get("evaluation") or {}).get("schema") == FM.SCHEMA:
            fingerprint_results[uid] = result["evaluation"]
    reasoning = evaluate_rule_set(
        rules, fingerprint_results, external_observations=external_observations,
        component_positions=component_positions, component_strengths=component_strengths,
        typed_observations=typed_observations, hunt_results=hunt_results,
    )
    source_graph = FKG.build_sample_graph(sample)
    missing_uids = [uid for uid in referenced_uids if uid not in features]
    non_fingerprint_uids = [uid for uid in referenced_uids if uid in features and uid not in fingerprint_results and not any(
        row["uid"] == uid for row in feature_errors
    )]
    target_record_errors = [
        {"uid": uid, **error_row}
        for uid, evaluation in fingerprint_results.items()
        for error_row in evaluation.get("target_record_errors") or []
    ]
    reasoning["summary"].update({
        "entry": sample["entry"],
        "features_evaluated": len(evaluations),
        "hunt_contexts_supplied": len(hunt_results),
        "referenced_uids": referenced_uids,
        "missing_uids": missing_uids,
        "non_fingerprint_evaluation_uids": non_fingerprint_uids,
        "feature_errors": feature_errors,
        "features_with_errors": len(feature_errors),
        "referenced_uids_accounted_for": (
            len(evaluations) + len(feature_errors) + len(missing_uids) == len(referenced_uids)
        ),
        "target_record_errors": target_record_errors,
        "target_record_error_count": len(target_record_errors),
        "component_position_records_supplied": sorted((component_positions or {}).keys()),
        "component_strength_records_supplied": sorted((component_strengths or {}).keys()),
        "typed_observation_records_supplied": sorted(typed_observations.keys()),
        "relation_contracts_compiled": len(relation_compilation["rules"]),
        "relation_contracts_unresolved": len(relation_compilation["issues"]),
        "relation_compilation_issues": relation_compilation["issues"],
        "component_position_overrides": position_overrides,
        "component_strength_overrides": strength_overrides,
        "adjudication_context_supplied": adjudication_context is not None,
        "verdicts_change_support": False,
        "rationales_automatically_become_rules": False,
        "typed_observation_uids": sorted({
            uid for rule in rules for contract in rule.get("saturation_peak_contracts") or []
            for uid in (contract["absorption_uid"], contract["saturation_uid"], contract["peak_uid"])
        }),
        "source_basis": evaluations[0]["source_basis"] if evaluations else "card_spectrum_candidate_reanalysis",
        "main_library_modified": False,
        "source_mineral_context": source_graph["summary"],
        "source_knowledge_graph_edges": len(source_graph["edges"]),
        "boundary": "Same-record stored-fingerprint B observations produce candidate H states only; no mineral confirmation or accuracy estimate.",
    })
    return {
        "schema": "fingerprint-reasoning-run/1.1",
        "identity": {"entry": sample["entry"]},
        "evaluations": evaluations,
        "fingerprint_reasoning": reasoning,
        "source_knowledge_graph": source_graph,
        "relation_compilation": relation_compilation,
        "adjudication_context": adjudication_context,
        "summary": reasoning["summary"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--cards-dir", type=Path, default=ROOT / "sample_parse_cards_20261022" / "sample_parse_cards")
    parser.add_argument("--usgs-dir", type=Path)
    parser.add_argument("--entry", required=True)
    parser.add_argument("--rules", type=Path, help="optional JSON rules; if omitted, compile explicit card structure relations")
    parser.add_argument("--no-card-relations", action="store_true", help="disable compilation of explicit card structure relations")
    parser.add_argument("--ledger", type=Path, default=ROOT / "parse_review_ledger.csv")
    parser.add_argument("--no-adjudication", action="store_true", help="omit current review context without changing evidence states")
    parser.add_argument("--constraints", type=Path, help="JSON object mapping UID to explicit matching constraints")
    parser.add_argument("--component-positions", type=Path, help="JSON mapping record → UID → measured position in µm")
    parser.add_argument("--component-strengths", type=Path, help="JSON mapping record → UID → declared local depth/strength")
    parser.add_argument("--typed-observations", type=Path, help="JSON mapping record → UID → measured typed observation; absorption positions must be measured, never nominal")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    library = json.loads(args.library.read_text(encoding="utf-8"))
    sample = next((item for item in library["samples"] if item["entry"] == args.entry), None)
    if sample is None:
        raise ValueError(f"library entry not found: {args.entry}")
    if args.rules:
        rule_payload = json.loads(args.rules.read_text(encoding="utf-8"))
        rules = rule_payload.get("rules") if isinstance(rule_payload, dict) else rule_payload
        if not isinstance(rules, list) or not rules:
            raise ValueError("--rules must contain a nonempty JSON list or an object with a nonempty rules list")
    else:
        rules = None
    constraints = json.loads(args.constraints.read_text(encoding="utf-8")) if args.constraints else {}
    component_positions = json.loads(args.component_positions.read_text(encoding="utf-8")) if args.component_positions else {}
    component_strengths = json.loads(args.component_strengths.read_text(encoding="utf-8")) if args.component_strengths else {}
    typed_observations = json.loads(args.typed_observations.read_text(encoding="utf-8")) if args.typed_observations else {}
    adjudication_context = None
    if not args.no_adjudication:
        import review_context as RC
        adjudication_context = RC.load_adjudication_context(library, sample["entry"], args.ledger)
    import spectral_proposition_engine as SPE
    repository = (
        SPE.OfficialRecordRepository(args.cards_dir, args.usgs_dir)
        if args.usgs_dir else SPE.CardRepository(args.cards_dir)
    )
    result = evaluate_sample(
        sample, repository, rules, constraints_by_uid=constraints,
        component_positions=component_positions, component_strengths=component_strengths,
        typed_observations=typed_observations,
        adjudication_context=adjudication_context,
        use_card_relations=not args.no_card_relations,
    )
    result["summary"]["library_revision"] = library["version_control"]["revision"]
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    for name, value in (
        ("evaluations", result["evaluations"]),
        ("reasoning", result["fingerprint_reasoning"]),
        ("knowledge_graph", result["source_knowledge_graph"]),
        ("relation_compilation", result["relation_compilation"]),
        ("adjudication", result["adjudication_context"]),
        ("summary", result["summary"]),
    ):
        (out / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
