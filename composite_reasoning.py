#!/usr/bin/env python3
"""Executable parent–main-component–shoulder contracts for composite spectra.

Nominal positions are never substituted for target measurements. A parent may be
only a container or may itself carry the main component. Parent and component
observations are correlated, and successful composite contracts create candidates
only, not mineral identity, independent evidence or writeback rights. Masking and
truncation relations preserve component ownership and never imply physical absence.
"""
import math

import diagnostic_decision as DD

SCHEMA = "composite-main-shoulder-reasoning/1.4"
OBSERVATION_PREFIX = "composite:"


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _validate_masking(contract, ordered_uids, required_uids, rule_id):
    masking = contract.get("masking")
    if masking is None:
        return
    if not isinstance(masking, dict):
        raise ValueError(f"{rule_id}/{contract['id']}: masking must be an object")
    missing = {"component_uid", "masked_by_uid", "mode", "masking_side"} - masking.keys()
    if missing:
        raise ValueError(f"{rule_id}/{contract['id']}: incomplete masking relation {sorted(missing)}")
    component_uid, masker_uid = masking["component_uid"], masking["masked_by_uid"]
    if component_uid not in ordered_uids:
        raise ValueError(f"{rule_id}/{contract['id']}: masked component must be ordered")
    if masker_uid not in required_uids or masker_uid in ordered_uids:
        raise ValueError(f"{rule_id}/{contract['id']}: masker must be a separate required rule member")
    if masking["mode"] not in {"truncated", "submerged"}:
        raise ValueError(f"{rule_id}/{contract['id']}: unsupported masking mode")
    if masking["masking_side"] not in {"left_edge", "right_edge"}:
        raise ValueError(f"{rule_id}/{contract['id']}: masking side must be left_edge or right_edge")
    if not isinstance(masking.get("allow_outside_parent_interval", False), bool):
        raise ValueError(f"{rule_id}/{contract['id']}: masking containment exception must be Boolean")
    interval = masking.get("masker_interval_um")
    if interval is not None and (
        not isinstance(interval, list) or len(interval) != 2
        or not all(_finite(v) for v in interval) or interval[0] >= interval[1]
    ):
        raise ValueError(f"{rule_id}/{contract['id']}: invalid masker interval")
    for key in ("component_role_in_masker", "masker_source_mineral"):
        if key in masking and (not isinstance(masking[key], str) or not masking[key]):
            raise ValueError(f"{rule_id}/{contract['id']}: {key} must be a nonempty string")


def _position_value(positions, uid):
    raw = positions.get(uid)
    if isinstance(raw, dict):
        raw = raw.get("position_um")
    return _number(raw)


def evaluate_masking(contract, observations, positions):
    """Evaluate explicit masking geometry without turning it into causal proof."""
    configured = contract.get("masking")
    if configured is None:
        return None
    component_uid, masker_uid = configured["component_uid"], configured["masked_by_uid"]
    component_position = _position_value(positions, component_uid)
    masker_position = _position_value(positions, masker_uid)
    result = {
        "component_uid": component_uid,
        "masked_by_uid": masker_uid,
        "mode": configured["mode"],
        "masking_side": configured["masking_side"],
        "component_role_in_masker": configured.get("component_role_in_masker"),
        "masker_source_mineral": configured.get("masker_source_mineral"),
        "component_position_um": component_position,
        "masker_position_um": masker_position,
        "masker_interval_um": configured.get("masker_interval_um"),
        "allow_outside_parent_interval": configured.get("allow_outside_parent_interval", False),
        "containment_exception_applied": False,
        "masking_causality_proven": False,
        "physical_absence_proven": False,
        "component_is_not_absent": True,
    }
    masker_state = _observation_state(observations, masker_uid)
    result["masker_observation_state"] = masker_state
    if masker_state == "violated":
        result.update(state="violated", reason="masker_observation_constraint")
        return result
    if masker_state != "satisfied" or component_position is None or masker_position is None:
        result.update(state="evidence_missing", reason="masking_observation_or_position_missing")
        return result
    wrong_side = (
        configured["masking_side"] == "right_edge" and component_position <= masker_position
    ) or (
        configured["masking_side"] == "left_edge" and component_position >= masker_position
    )
    if wrong_side:
        result.update(state="violated", reason="masking_edge_direction_violated")
        return result
    interval = configured.get("masker_interval_um")
    if interval is not None and not all(interval[0] <= value <= interval[1] for value in (component_position, masker_position)):
        result.update(state="violated", reason="masking_component_or_masker_outside_masker_interval")
        return result
    result.update(state="satisfied", reason="masking_edge_and_interval_constraints_satisfied")
    return result


def _validate_doublet(contract, ordered_uids, rule_id):
    doublet = contract.get("doublet_members")
    if doublet is None:
        return
    if not isinstance(doublet, dict):
        raise ValueError(f"{rule_id}/{contract['id']}: doublet_members must be an object")
    missing = {"short_wavelength_uid", "long_wavelength_uid"} - doublet.keys()
    if missing:
        raise ValueError(f"{rule_id}/{contract['id']}: incomplete doublet membership {sorted(missing)}")
    short_uid, long_uid = doublet["short_wavelength_uid"], doublet["long_wavelength_uid"]
    if short_uid not in ordered_uids or long_uid not in ordered_uids or short_uid == long_uid:
        raise ValueError(f"{rule_id}/{contract['id']}: doublet members must be distinct ordered components")
    order = contract["position_order"]
    if order.index(short_uid) >= order.index(long_uid):
        raise ValueError(f"{rule_id}/{contract['id']}: short-wavelength member must precede the long-wavelength member")
    separation = doublet.get("separation_range_um")
    if separation is not None and (
        not isinstance(separation, list) or len(separation) != 2
        or not all(_finite(v) for v in separation)
        or separation[0] < 0 or separation[0] > separation[1]
    ):
        raise ValueError(f"{rule_id}/{contract['id']}: invalid doublet separation_range_um")


def evaluate_doublet(contract, positions):
    """Evaluate two main-band members without calling either one a shoulder."""
    configured = contract.get("doublet_members")
    if configured is None:
        return None
    short_uid, long_uid = configured["short_wavelength_uid"], configured["long_wavelength_uid"]
    short_position = _position_value(positions, short_uid)
    long_position = _position_value(positions, long_uid)
    result = {
        "short_wavelength_uid": short_uid,
        "long_wavelength_uid": long_uid,
        "short_position_um": short_position,
        "long_position_um": long_position,
        "separation_um": None,
        "separation_range_um": configured.get("separation_range_um"),
        "relation": "same_doublet_main_band_membership",
        "member_relation_is_shoulder_inference": False,
        "phase_identity_proven": False,
        "crystallinity_evaluated": False,
        "physical_absence_proven": False,
    }
    if short_position is None or long_position is None:
        result.update(state="evidence_missing", reason="doublet_member_position_missing")
        return result
    separation = long_position - short_position
    result["separation_um"] = separation
    if separation <= 0:
        result.update(state="violated", reason="doublet_member_order_violated")
        return result
    acceptance = configured.get("separation_range_um")
    if acceptance is not None and not acceptance[0] <= separation <= acceptance[1]:
        result.update(state="violated", reason="doublet_separation_range_violated")
        return result
    result.update(state="satisfied", reason="doublet_membership_order_and_declared_separation_satisfied")
    return result


def _validate_relative_strength(contract, ordered_uids, rule_id):
    strength = contract.get("relative_strength")
    if strength is None:
        return
    if not isinstance(strength, dict):
        raise ValueError(f"{rule_id}/{contract['id']}: relative_strength must be an object")
    missing = {"metric", "numerator_uid", "denominator_uid"} - strength.keys()
    if missing:
        raise ValueError(f"{rule_id}/{contract['id']}: incomplete relative_strength {sorted(missing)}")
    if strength["metric"] not in {"shoulder_to_main_depth_ratio", "short_to_long_depth_ratio"}:
        raise ValueError(f"{rule_id}/{contract['id']}: unsupported relative-strength metric")
    numerator, denominator = strength["numerator_uid"], strength["denominator_uid"]
    if numerator not in ordered_uids or denominator not in ordered_uids or numerator == denominator:
        raise ValueError(f"{rule_id}/{contract['id']}: relative-strength endpoints must be distinct ordered components")
    acceptance = strength.get("acceptance_range")
    if acceptance is not None:
        if not isinstance(acceptance, list) or len(acceptance) != 2 or not all(_finite(v) for v in acceptance):
            raise ValueError(f"{rule_id}/{contract['id']}: invalid relative-strength acceptance_range")
        if acceptance[0] < 0 or acceptance[0] > acceptance[1]:
            raise ValueError(f"{rule_id}/{contract['id']}: invalid relative-strength acceptance bounds")


def validate_composite_contracts(rule):
    """Validate declarative composite contracts without touching sample data."""
    contracts = rule.get("composite_contracts") or []
    if not isinstance(contracts, list):
        raise ValueError(f"{rule['id']}: composite_contracts must be a list")
    required_uids = set(rule["required_uids"])
    seen_ids = set()
    for contract in contracts:
        if not isinstance(contract, dict):
            raise ValueError(f"{rule['id']}: composite contract must be an object")
        missing = {"id", "parent_uid", "component_roles", "position_order"} - contract.keys()
        if missing:
            raise ValueError(f"{rule['id']}: incomplete composite contract {sorted(missing)}")
        contract_id = contract["id"]
        if not isinstance(contract_id, str) or not contract_id or contract_id in seen_ids:
            raise ValueError(f"{rule['id']}: composite IDs must be nonempty and unique")
        seen_ids.add(contract_id)
        if contract.get("required", True) is not True and contract.get("required") is not False:
            raise ValueError(f"{rule['id']}/{contract_id}: required must be Boolean")
        parent_uid = contract["parent_uid"]
        parent_role = contract.get("parent_role", "composite_parent")
        if parent_role not in {"composite_parent", "main_component"}:
            raise ValueError(f"{rule['id']}/{contract_id}: unsupported parent_role")
        if parent_uid not in required_uids:
            raise ValueError(f"{rule['id']}/{contract_id}: parent must be a required rule member")
        roles = contract["component_roles"]
        if not isinstance(roles, dict) or not roles:
            raise ValueError(f"{rule['id']}/{contract_id}: component_roles must be nonempty")
        if parent_uid in roles:
            raise ValueError(f"{rule['id']}/{contract_id}: parent cannot also be its own component")
        if any(uid not in required_uids for uid in roles):
            raise ValueError(f"{rule['id']}/{contract_id}: all components must be required rule members")
        if any(not isinstance(role, str) or not role for role in roles.values()):
            raise ValueError(f"{rule['id']}/{contract_id}: component roles must be nonempty strings")
        order = contract["position_order"]
        if not isinstance(order, list) or len(order) < 2 or len(order) != len(set(order)):
            raise ValueError(f"{rule['id']}/{contract_id}: position_order needs at least two unique UIDs")
        ordered_uids = set(roles) | ({parent_uid} if parent_role == "main_component" else set())
        if set(order) != ordered_uids:
            raise ValueError(f"{rule['id']}/{contract_id}: position_order must cover each component and a parent-carried main exactly once")
        nominal = contract.get("nominal_positions_um") or {}
        tolerances = contract.get("position_tolerances_um") or {}
        if not isinstance(nominal, dict) or not isinstance(tolerances, dict):
            raise ValueError(f"{rule['id']}/{contract_id}: nominal positions and tolerances must be objects")
        if set(nominal) != set(tolerances):
            raise ValueError(f"{rule['id']}/{contract_id}: nominal positions and tolerances must have matching UIDs")
        for uid, value in nominal.items():
            if uid not in ordered_uids or not _finite(value):
                raise ValueError(f"{rule['id']}/{contract_id}: invalid nominal position for {uid}")
            if not _finite(tolerances[uid]) or tolerances[uid] <= 0:
                raise ValueError(f"{rule['id']}/{contract_id}: invalid position tolerance for {uid}")
        minerals = contract.get("source_minerals") or {}
        if not isinstance(minerals, dict) or any(uid not in ordered_uids for uid in minerals):
            raise ValueError(f"{rule['id']}/{contract_id}: source_minerals must reference components")
        if any(not isinstance(value, str) or not value for value in minerals.values()):
            raise ValueError(f"{rule['id']}/{contract_id}: source minerals must be nonempty strings")
        interval = contract.get("parent_interval_um")
        if interval is not None:
            if not isinstance(interval, list) or len(interval) != 2 or not all(_finite(v) for v in interval) or interval[0] >= interval[1]:
                raise ValueError(f"{rule['id']}/{contract_id}: invalid parent interval")
            for uid, value in nominal.items():
                if not interval[0] <= value <= interval[1]:
                    raise ValueError(f"{rule['id']}/{contract_id}: nominal position outside parent interval: {uid}")
        _validate_relative_strength(contract, ordered_uids, rule["id"])
        _validate_masking(contract, ordered_uids, required_uids, rule["id"])
        _validate_doublet(contract, ordered_uids, rule["id"])
    return contracts


def composite_stages(rule):
    return [
        {
            "observation": OBSERVATION_PREFIX + contract["id"],
            "required": contract.get("required", True),
            "role": "required_composite_main_shoulder_contract" if contract.get("required", True) else "supporting_composite_contract",
            "source": rule["source"],
        }
        for contract in rule.get("composite_contracts") or []
    ]


def _observation_state(observations, uid):
    return (observations.get(f"fingerprint:{uid}") or {}).get("state", "evidence_missing")


def _number(raw):
    if isinstance(raw, dict):
        raw = raw.get("value", raw.get("depth"))
    if raw is None or isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def evaluate_relative_strength(contract, strengths=None):
    """Compute a declared shoulder/main ratio without assigning crystallinity."""
    configured = contract.get("relative_strength")
    if configured is None:
        return None
    if not isinstance(strengths, dict):
        strengths = {}
    numerator_uid, denominator_uid = configured["numerator_uid"], configured["denominator_uid"]
    numerator = _number(strengths.get(numerator_uid))
    denominator = _number(strengths.get(denominator_uid))
    result = {
        "metric": configured["metric"],
        "formula": (
            "shoulder_depth / main_depth"
            if configured["metric"] == "shoulder_to_main_depth_ratio"
            else "short_wavelength_depth / long_wavelength_depth"
        ),
        "numerator_uid": numerator_uid,
        "denominator_uid": denominator_uid,
        "numerator_value": numerator,
        "denominator_value": denominator,
        "value": None,
        "acceptance_range": configured.get("acceptance_range"),
        "computed_from_explicit_component_inputs": True,
        "crystallinity_classification_performed": False,
        "structural_crystallinity_evaluated": False,
        "mixture_causality_proven": False,
    }
    if numerator is None or denominator is None:
        result.update(state="evidence_missing", reason="component_strength_missing_or_malformed")
        return result
    if numerator < 0 or denominator <= 0:
        result.update(state="evidence_missing", reason="invalid_component_strength_geometry")
        return result
    value = numerator / denominator
    result["value"] = value
    acceptance = configured.get("acceptance_range")
    if acceptance is not None and not acceptance[0] <= value <= acceptance[1]:
        result.update(state="violated", reason="relative_strength_acceptance_range_violated")
    else:
        reason = "relative_strength_in_declared_range" if acceptance is not None else "relative_strength_computed_without_crystallinity_threshold"
        result.update(state="satisfied", reason=reason)
    return result


def evaluate_contract(contract, record, observations, positions=None, strengths=None):
    """Evaluate one contract on one record using only supplied target positions."""
    if not isinstance(positions, dict):
        positions = {}
    positions = positions or {}
    order = contract["position_order"]
    roles = contract["component_roles"]
    parent_role = contract.get("parent_role", "composite_parent")
    nominal = contract.get("nominal_positions_um") or {}
    tolerances = contract.get("position_tolerances_um") or {}
    minerals = contract.get("source_minerals") or {}
    components = []
    for uid in order:
        position = _position_value(positions, uid)
        component = {
            "uid": uid,
            "role": roles.get(uid, parent_role),
            "is_parent_carried_main": uid == contract["parent_uid"] and parent_role == "main_component",
            "observation_state": _observation_state(observations, uid),
            "measured_position_um": position,
            "nominal_position_um": nominal.get(uid),
            "position_tolerance_um": tolerances.get(uid),
            "position_offset_um": position - nominal[uid] if position is not None and uid in nominal else None,
            "source_mineral": minerals.get(uid),
            "source_mineral_is_provenance_not_target_identity": True,
        }
        if position is None:
            component["position_state"] = "evidence_missing"
        elif uid in nominal and abs(position - nominal[uid]) > tolerances[uid]:
            component["position_state"] = "violated"
        else:
            component["position_state"] = "satisfied"
        components.append(component)

    observation_uids = list(dict.fromkeys([contract["parent_uid"], *order]))
    observation_states = [_observation_state(observations, uid) for uid in observation_uids]
    position_states = [row["position_state"] for row in components]
    measured = [row["measured_position_um"] for row in components]
    relative_strength = evaluate_relative_strength(contract, strengths)
    masking = evaluate_masking(contract, observations, positions)
    doublet = evaluate_doublet(contract, positions)
    violations = []
    if any(state == "violated" for state in observation_states + position_states):
        violations.append("component_observation_or_position_constraint")
    if all(value is not None for value in measured):
        if any(right <= left for left, right in zip(measured, measured[1:])):
            violations.append("component_position_order")
        interval = contract.get("parent_interval_um")
        if interval is not None:
            outside_uids = [
                row["uid"] for row in components
                if not interval[0] <= row["measured_position_um"] <= interval[1]
            ]
            exception_uids = []
            if masking is not None and masking["allow_outside_parent_interval"]:
                exception_uids = [uid for uid in outside_uids if uid == masking["component_uid"]]
            if exception_uids:
                masking["containment_exception_applied"] = True
                masking["containment_exception_uids"] = exception_uids
            if set(outside_uids) - set(exception_uids):
                violations.append("component_outside_parent_interval")
    elif any(state == "evidence_missing" for state in observation_states + position_states):
        violations.append("required_component_or_position_missing")
    if relative_strength is not None:
        if relative_strength["state"] == "violated":
            violations.append("relative_strength_constraint")
        elif relative_strength["state"] == "evidence_missing":
            violations.append("required_relative_strength_missing")
    if masking is not None:
        if masking["state"] == "violated":
            violations.append("masking_geometry_constraint")
        elif masking["state"] == "evidence_missing":
            violations.append("required_masking_geometry_missing")
    if doublet is not None:
        if doublet["state"] == "violated":
            violations.append("doublet_membership_constraint")
        elif doublet["state"] == "evidence_missing":
            violations.append("required_doublet_member_missing")

    if "component_observation_or_position_constraint" in violations or "component_position_order" in violations or "component_outside_parent_interval" in violations or "relative_strength_constraint" in violations or "masking_geometry_constraint" in violations or "doublet_membership_constraint" in violations:
        state = "violated"
        reason = "+".join(violations)
    elif violations or any(state == "evidence_missing" for state in observation_states + position_states):
        state = "evidence_missing"
        reason = "+".join(violations) if violations else "required_component_or_position_missing"
    else:
        state = "satisfied"
        reason = "composite_order_containment_and_declared_tolerances_satisfied"
    return DD.observation(
        state,
        schema=SCHEMA,
        composite_id=contract["id"],
        record=record,
        parent_uid=contract["parent_uid"],
        parent_role=parent_role,
        parent_carries_main=parent_role == "main_component",
        parent_observation_state=_observation_state(observations, contract["parent_uid"]),
        components=components,
        relative_strength=relative_strength,
        masking=masking,
        doublet=doublet,
        reason=reason,
        same_record_required=True,
        parent_and_components_independent=False,
        independent_evidence_established=False,
        mineral_attribution_proven=False,
        physical_absence_proven=False,
        writeback_eligible=False,
    )


def composite_observations(rule, record, observations, positions=None, strengths=None):
    return {
        OBSERVATION_PREFIX + contract["id"]: evaluate_contract(contract, record, observations, positions, strengths)
        for contract in rule.get("composite_contracts") or []
    }
