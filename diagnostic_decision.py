#!/usr/bin/env python3
"""Ordered diagnostic-rule evaluation with explicit non-assignment states.

Typed spectral evaluators produce observations.  This module only combines them
through declared diagnostic stages: required observations cannot be rescued by
supporting evidence, optional conflicts remain visible, and no score is treated
as a posterior probability.  The design is a system formalization of diagnostic
feature scope and sequential expert decisions, not a Tetracorder reimplementation.
"""
import json
from pathlib import Path

STATES = {"satisfied", "violated", "evidence_missing", "not_applicable"}
SCHEMA = "diagnostic-decision-rules/1.0"


def observation(state, **detail):
    if state not in STATES:
        raise ValueError(f"unsupported observation state: {state}")
    return {"state": state, **detail}


def validate_registry(registry):
    if registry.get("schema") != SCHEMA:
        raise ValueError("unsupported diagnostic decision schema")
    rules = registry.get("rules") or []
    if not rules:
        raise ValueError("diagnostic decision registry is empty")
    ids = []
    for rule in rules:
        required_fields = {"id", "H_candidate", "source", "ordered_stages", "writeback_eligible"}
        missing = required_fields - rule.keys()
        if missing:
            raise ValueError(f"incomplete diagnostic rule {rule.get('id')}: {sorted(missing)}")
        if rule["writeback_eligible"] is not False:
            raise ValueError("diagnostic candidates cannot enable automatic writeback")
        if not rule["ordered_stages"]:
            raise ValueError(f"{rule['id']}: no diagnostic stages")
        if not any(stage.get("required") for stage in rule["ordered_stages"]):
            raise ValueError(f"{rule['id']}: at least one required diagnostic observation is mandatory")
        seen = set()
        for stage in rule["ordered_stages"]:
            key = stage.get("observation")
            if not key or key in seen:
                raise ValueError(f"{rule['id']}: observation keys must be nonempty and unique")
            seen.add(key)
            if "required" not in stage:
                raise ValueError(f"{rule['id']}/{key}: required must be explicit")
        ids.append(rule["id"])
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate diagnostic rule identifiers")
    return registry


def evaluate_rule(rule, observations):
    """Evaluate ordered observations without ranking or majority voting.

    Explicit state precedence:
      1. required violated          -> contradicted
      2. required evidence_missing  -> unresolved_required_evidence_missing
      3. required not_applicable    -> not_applicable
      4. optional violated          -> unresolved_competing_evidence
      5. otherwise                  -> candidate_supported_not_confirmed

    Design decision for (3) versus (4) (audit D4/REPORT low-severity item):
      a required ``not_applicable`` is a domain/scope gate — the rule's
      diagnostic mechanism does not apply under the measurement conditions
      (e.g. the terrestrial atmosphere blocks the water window). Outside that
      domain, optional observations interpreted within the rule's assumptions
      are not independent evidence against an applicable hypothesis, so the
      rule reports ``not_applicable`` rather than ``unresolved_competing_evidence``.
      Optional violations are still retained verbatim in ``optional_violated``
      and ``ordered_trace`` (never hidden), and required violated/missing still
      outrank both. Note: this explicitly orders required not_applicable ahead
      of optional violated (previously an uncommented order was the reverse).
    """
    trace = []
    required_violated = []
    optional_violated = []
    required_missing = []
    required_not_applicable = []
    for order, stage in enumerate(rule["ordered_stages"], start=1):
        key = stage["observation"]
        observed = observations.get(key)
        if observed is None:
            state = "evidence_missing"
            detail = {"resolution": "observation_not_supplied"}
        else:
            state = observed.get("state", "evidence_missing")
            if state not in STATES:
                raise ValueError(f"{rule['id']}/{key}: unsupported state {state}")
            detail = {k: v for k, v in observed.items() if k != "state"}
        required = bool(stage["required"])
        row = {
            **detail,
            "order": order,
            "observation": key,
            "required": required,
            "state": state,
            "stage_role": stage.get("role", "diagnostic" if required else "supporting"),
            "source": stage.get("source", rule["source"]),
        }
        trace.append(row)
        if state == "violated":
            (required_violated if required else optional_violated).append(key)
        elif state == "evidence_missing" and required:
            required_missing.append(key)
        elif state == "not_applicable" and required:
            required_not_applicable.append(key)
    if required_violated:
        state = "contradicted"
        reason = "required_diagnostic_observation_violated"
    elif required_missing:
        state = "unresolved_required_evidence_missing"
        reason = "required_diagnostic_observation_missing"
    elif required_not_applicable:
        # Domain gate outranks optional conflicts (see docstring); optional_violated
        # and ordered_trace below keep the competing observations visible.
        state = "not_applicable"
        reason = "required_diagnostic_observation_not_applicable"
    elif optional_violated:
        state = "unresolved_competing_evidence"
        reason = "optional_or_competing_observation_violated"
    else:
        state = "candidate_supported_not_confirmed"
        reason = "all_required_diagnostic_observations_satisfied"
    return {
        "schema": "diagnostic-decision-evaluation/1.0",
        "rule_id": rule["id"],
        "H_candidate": rule["H_candidate"],
        "state": state,
        "reason": reason,
        "ordered_trace": trace,
        "required_violated": required_violated,
        "optional_violated": optional_violated,
        "required_missing": required_missing,
        "required_not_applicable": required_not_applicable,
        "required_satisfied_count": sum(row["required"] and row["state"] == "satisfied" for row in trace),
        "supporting_satisfied_count": sum(not row["required"] and row["state"] == "satisfied" for row in trace),
        "majority_vote_used": False,
        "score_computed": False,
        "posterior_probability_computed": False,
        "independent_validation": False,
        "H_state": "candidate_not_independently_confirmed",
        "writeback_eligible": False,
    }


def evaluate_registry(registry, observations_by_rule):
    validate_registry(registry)
    evaluations = [
        evaluate_rule(rule, observations_by_rule.get(rule["id"], {}))
        for rule in registry["rules"]
    ]
    supported = [row["rule_id"] for row in evaluations if row["state"] == "candidate_supported_not_confirmed"]
    states = {}
    for row in evaluations:
        states[row["state"]] = states.get(row["state"], 0) + 1
    return {
        "evaluations": evaluations,
        "summary": {
            "schema": "diagnostic-decision-summary/1.0",
            "rules_evaluated": len(evaluations),
            "states": dict(sorted(states.items())),
            "candidate_rule_ids_for_review": supported,
            "assignment_state": "candidate_assignments_available_for_review" if supported else "no_assignment_supported",
            "confirmed_mineral_assignments": 0,
            "posterior_probabilities_computed": 0,
            "majority_votes_used": 0,
            "independent_validation": False,
            "writeback_eligible_objects": 0,
        },
    }


def presence_observation(result, **detail):
    """Adapt a typed proposition result to a presence requirement.

    Mapping contract (B-side observations only; never H confirmation):
      - positive typed observation states -> satisfied
      - ok-qualified non-detection states (``not_observed_on_qualified_record``,
        ``absence_not_detected_above_threshold``, ...) -> violated
      - ``not_observed_on_decoupled_non_detection`` -> evidence_missing: it
        derives from non-ok ``noise_level`` records with usable geometry and
        position, so it expresses a model-scoped non-detection without vetoing
        a required presence stage as a qualified negative would.
      - ``presence_unresolved_raw_edge_minimum`` and all other unresolved
        states -> evidence_missing.
    """
    evaluation = result.get("evaluation") or {}
    state = evaluation.get("state", "")
    availability = evaluation.get("diagnostic_availability", "")
    if str(availability).startswith("not_testable_"):
        return observation(
            "evidence_missing", proposition=result.get("identity"), measured_state=state,
            diagnostic_availability=availability,
            H_state=result.get("H_state", "not_independently_evaluated"),
            resolution="diagnostic_availability_not_testable", **detail,
        )
    positive = {
        "support_on_qualified_record", "weak_support_on_qualified_record",
        "region_observation_available_for_review", "peak_observation_available_for_review",
        "shoulder_observation_available_for_review", "truncated_shoulder_observation_available_for_review",
        "edge_observation_available_for_review", "series_observation_available_for_review",
        "slope_break_superposition_observation_available_for_review",
        "shoulder_detected_candidate", "shoulder_detected_candidate_requires_review",
        "shoulder_CR_structure_present_raw_endpoint_limited", "fingerprint_present_on_qualified_record",
        "absence_contradicted_by_detected_band",
    }
    negative_prefixes = ("not_observed_on_qualified_record", "absence_not_detected_above_threshold", "peak_not_detected_above_threshold", "edge_not_detected_above_threshold", "region_trend_semantic_mismatch")
    if state == "region_observation_available_for_review" and evaluation.get("trend_semantic_compatibility") == "contradicted":
        mapped = "violated"
    elif state == "region_observation_available_for_review" and evaluation.get("trend_semantic_compatibility") in {"mixed", "not_detected"}:
        mapped = "evidence_missing"
    elif state == "ratio_observation_available_for_review":
        mapped = "satisfied" if evaluation.get("ratio_range_accepted") else "evidence_missing"
    elif state in positive:
        mapped = "satisfied"
    elif state in ("not_observed_on_decoupled_non_detection", "presence_unresolved_raw_edge_minimum"):
        mapped = "evidence_missing"
        detail = {"resolution": "non_ok_or_unresolved_record_conditions_not_a_qualified_negative", **detail}
    elif state.startswith(negative_prefixes):
        mapped = "violated"
    else:
        mapped = "evidence_missing"
    if state.endswith("requires_review"):
        detail.setdefault("review_required", True)
    return observation(mapped, proposition=result.get("identity"), measured_state=state, H_state=result.get("H_state", "not_independently_evaluated"), **detail)


def guard_observation(result, rule_id, **detail):
    """Read a Clark or expert guard without inferring satisfaction from prose."""
    for context_name in ("expert_context", "clark_context"):
        context = result.get(context_name) or {}
        for guard in context.get("guards") or []:
            if guard.get("rule_id") == rule_id:
                status = guard.get("status", "evidence_missing")
                availability = guard.get("diagnostic_availability", "")
                if str(availability).startswith("not_testable_"):
                    status = "evidence_missing"
                if context_name == "clark_context" and guard.get("state_binding") is False and status == "violated":
                    status = "evidence_missing"
                    detail = {"resolution": "nonbinding_scope_guard_cannot_contradict_H", **detail}
                return observation(status, guard_state=guard.get("state"), diagnostic_availability=availability or None, state_binding=guard.get("state_binding"), source=guard.get("source"), **detail)
    return observation("evidence_missing", resolution=f"guard_{rule_id}_not_triggered", **detail)


def hunt_record_observation(context, rule_id, record, **detail):
    """Adapt one Hunt rule/record B group without consuming its H label."""
    candidate = next((row for row in (context or {}).get("candidates") or [] if row.get("rule_id") == rule_id), None)
    if candidate is None:
        return observation("evidence_missing", record=record, rule_id=rule_id, resolution="hunt_rule_not_triggered", **detail)
    scope = candidate.get("measurement_scope") or {}
    if candidate.get("state") == "not_applicable" or scope.get("status") == "not_applicable":
        return observation("not_applicable", record=record, rule_id=rule_id, H_state=candidate.get("H_state"), **detail)
    if scope and scope.get("status") != "satisfied":
        return observation("evidence_missing", record=record, rule_id=rule_id, resolution="hunt_measurement_scope_not_satisfied", H_state=candidate.get("H_state"), **detail)
    if candidate.get("state") in {"unresolved_competing_mechanisms", "unresolved_competing_record_states", "evidence_missing_measurement_preconditions"}:
        return observation("evidence_missing", record=record, rule_id=rule_id, candidate_state=candidate.get("state"), H_state=candidate.get("H_state"), **detail)
    row = next((item for item in candidate.get("records") or [] if item.get("record") == record), None)
    if row is None:
        return observation("evidence_missing", record=record, rule_id=rule_id, resolution="hunt_record_not_observed", H_state=candidate.get("H_state"), **detail)
    if row.get("B_availability_state") != "satisfied":
        mapped = "not_applicable" if row.get("state") == "not_applicable" else "evidence_missing"
    elif row.get("state") == "candidate_supported_not_confirmed" and candidate.get("state") in {"candidate_supported_not_confirmed", "weak_candidate_supported_not_confirmed"}:
        mapped = "satisfied"
    elif row.get("state") == "contradicted":
        mapped = "violated"
    elif row.get("state") == "not_applicable":
        mapped = "not_applicable"
    else:
        mapped = "evidence_missing"
    return observation(
        mapped, record=record, rule_id=rule_id,
        B_availability_state=row.get("B_availability_state"),
        candidate_state=candidate.get("state"), record_hypothesis_state=row.get("state"),
        H_state=candidate.get("H_state", "candidate_not_independently_confirmed"),
        **detail,
    )


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
