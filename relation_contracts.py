#!/usr/bin/env python3
"""Compile explicit card structure fields into candidate-only reasoning rules.

Source wavelengths define declared order only. Target positions are read from
raw/CR vector measurements on the same source record, never from nominal labels.
"""
import math

import composite_reasoning as CMP


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _source_minerals(feature):
    values = [str(value).strip() for value in feature.get("attributions") or [] if str(value).strip()]
    return "|".join(values) if values else None


def _issue(entry, parent_uid, reason, detail=None):
    row = {"entry": entry, "parent_uid": parent_uid, "state": "evidence_missing", "reason": reason}
    if detail is not None:
        row["detail"] = detail
    return row


def compile_sample(sample):
    """Compile explicit parent/component declarations, preserving unresolved issues.

    Contract-validation failures from CMP.validate_composite_contracts and
    malformed relation declarations are recorded in ``issues`` (state
    ``evidence_missing``, never physical absence) and never raised, so one
    malformed relation cannot abort compilation of sibling relations. Explicit
    rules supplied outside compilation are validated separately and raise
    ValueError on contract errors.
    """
    features = {feature["uid"]: feature for feature in sample.get("features") or []}
    rules, issues = [], []
    for parent in sample.get("features") or []:
        component_uids = parent.get("component_uids") or []
        if not component_uids:
            continue
        if not isinstance(component_uids, list) or any(
            not isinstance(uid, str) or not uid for uid in component_uids
        ):
            issues.append(_issue(sample["entry"], parent.get("uid"), "component_uids_invalid"))
            continue
        contract_id = f"{sample['entry']}:{parent['uid']}"
        if len(component_uids) != len(set(component_uids)) or parent["uid"] in component_uids:
            issues.append(_issue(sample["entry"], parent["uid"], "duplicate_or_self_component"))
            continue
        if any(uid not in features for uid in component_uids):
            issues.append(_issue(sample["entry"], parent["uid"], "component_uid_not_present_in_sample"))
            continue
        is_doublet = parent.get("relation") == "doublet" or "doublet" in (parent.get("modifiers") or [])
        raw_roles = parent.get("component_roles")
        if raw_roles is not None and not isinstance(raw_roles, dict):
            issues.append(_issue(sample["entry"], parent["uid"], "component_roles_invalid"))
            continue
        roles = dict(raw_roles or {})
        if not roles and is_doublet:
            roles = {uid: "doublet_member" for uid in component_uids}
        if not roles:
            issues.append({"entry": sample["entry"], "parent_uid": parent["uid"], "state": "evidence_missing", "reason": "component_roles_not_declared"})
            continue
        if set(roles) != set(component_uids) or any(not isinstance(role, str) or not role for role in roles.values()):
            issues.append({"entry": sample["entry"], "parent_uid": parent["uid"], "state": "evidence_missing", "reason": "component_roles_do_not_cover_declared_components"})
            continue
        parent_role = parent.get("parent_role")
        parent_role_basis = "explicit_parent_role" if parent_role else "multi_component_container"
        if parent_role is None and len(component_uids) == 1:
            if parent.get("status") == "ok" and (parent.get("spectral_fingerprint") or {}).get("status") == "recorded":
                parent_role = "main_component"
                parent_role_basis = "single_component_plus_recorded_parent_fingerprint"
            else:
                issues.append({
                    "entry": sample["entry"], "parent_uid": parent["uid"], "state": "evidence_missing",
                    "reason": "single_component_parent_role_and_fingerprint_unresolved",
                })
                continue
        if parent_role is None:
            parent_role = "composite_parent"
        ordered_objects = [features[uid] for uid in component_uids]
        if parent_role == "main_component":
            ordered_objects.append(parent)
        if any(not _finite(feature.get("wavelength")) for feature in ordered_objects):
            issues.append({"entry": sample["entry"], "parent_uid": parent["uid"], "state": "evidence_missing", "reason": "source_order_position_missing"})
            continue
        ordered_objects = sorted(ordered_objects, key=lambda feature: feature["wavelength"])
        order = [feature["uid"] for feature in ordered_objects]
        source_positions = {feature["uid"]: feature["wavelength"] for feature in ordered_objects}
        contract = {
            "id": contract_id,
            "parent_uid": parent["uid"],
            "parent_role": parent_role,
            "parent_role_basis": parent_role_basis,
            "component_roles": roles,
            "position_order": order,
            "source_positions_um_are_not_target_measurements": True,
            "source_positions_um": source_positions,
            "source_minerals": {
                uid: _source_minerals(features[uid]) for uid in component_uids if _source_minerals(features[uid])
            },
            "source": "explicit_card_structure_fields",
        }
        if parent.get("interval") is not None:
            contract["parent_interval_um"] = parent["interval"]
        if is_doublet and len(component_uids) == 2:
            short_uid = min(component_uids, key=lambda uid: features[uid]["wavelength"])
            long_uid = max(component_uids, key=lambda uid: features[uid]["wavelength"])
            contract["doublet_members"] = {
                "short_wavelength_uid": short_uid,
                "long_wavelength_uid": long_uid,
            }
        for key in ("relative_strength", "masking"):
            if parent.get(key) is not None:
                contract[key] = parent[key]
        required_uids = list(dict.fromkeys([parent["uid"], *order]))
        masking = contract.get("masking")
        if isinstance(masking, dict) and masking.get("masked_by_uid"):
            required_uids.append(masking["masked_by_uid"])
        rule = {
            "id": contract_id,
            "H_candidate": f"reviewed relation candidate for {parent['uid']}",
            "source": "explicit card structure; measured target geometry required separately",
            "required_uids": required_uids,
            "optional_uids": [],
            "composite_contracts": [contract],
            "writeback_eligible": False,
        }
        try:
            CMP.validate_composite_contracts(rule)
        except ValueError as error:
            issues.append(_issue(
                sample["entry"], parent["uid"], "composite_contract_validation_failed", str(error),
            ))
            continue
        rules.append(rule)
    return {
        "schema": "card-relation-contract-compilation/1.0",
        "entry": sample["entry"],
        "rules": rules,
        "issues": issues,
        "summary": {
            "relations_declared": sum(bool(feature.get("component_uids")) for feature in sample.get("features") or []),
            "relations_compiled": len(rules),
            "relations_unresolved": len(issues),
            "source_positions_used_as_target_measurements": False,
            "missing_relations_are_physical_absence": False,
            "writeback_eligible": False,
        },
    }


def measured_inputs(sample, geometry="CR"):
    """Read measured component positions/depths independently per source record."""
    if geometry not in {"CR", "raw"}:
        raise ValueError("geometry must be CR or raw")
    positions, strengths = {}, {}
    for feature in sample.get("features") or []:
        record = (feature.get("source") or {}).get("record")
        vector = feature.get("vector") or {}
        if not record or not isinstance(vector, dict):
            continue
        key = "cr_band_pos" if geometry == "CR" else "raw_band_pos"
        position = vector.get(key)
        if _finite(position):
            positions.setdefault(record, {})[feature["uid"]] = position
        depth = vector.get("depth")
        if _finite(depth):
            strengths.setdefault(record, {})[feature["uid"]] = depth
    return positions, strengths
