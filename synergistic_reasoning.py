#!/usr/bin/env python3
"""Same-record expert-valid fingerprint synergy under Hunt/Clark constraints.

The L1-L4 scale is ordinal expert-evidence synergy, never probability. Expert
valid fingerprints and semantics remain valid when algorithmic replay is
unresolved. Structural parents, shoulders and ratio components do not create
independent evidence units. Records never add support to one another.
"""
import argparse
import collections
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import card_mechanism_synthesis as CMS
import fingerprint_knowledge_graph as FKG
import diagnostic_decision as DD
import clay_structural_inference as CSI
import expert_evidence as EE
from clay_structural_inference import _guard_applies_to_record

SCHEMA = "expert-valid-genetic-synergy/1.3"
CARRIER_ONLY_LABEL = re.compile(
    r"^(?:ree|f-f|c-h|cu2\+|ni2\+|fe2\+|fe3\+|iron|sulfur|copper|nickel|cobalt|co2\+|mn2\+|cr3\+|electronic|vibrational|crystal.field|charge.transfer)$",
    re.I,
)
LEVELS = {
    1: "single_valid_fingerprint",
    2: "compatible_fingerprint_or_structured_morphology_synergy",
    3: "multi_region_or_expert_genetic_model_synergy",
    4: "Hunt_Clark_same_record_mechanism_constrained_synergy",
}
SUPPORTED_HUNT_STATES = {
    "candidate_supported_not_confirmed", "weak_candidate_supported_not_confirmed",
}
CLARK_PHYSICAL_RULES = {
    "continuum_division", "water_hydroxyl_pair", "raw_continuum_sanity",
    "band_2p3_cross_family_disambiguation", "coating_optical_thickness",
    "mixture_model_required", "grain_size_nonmonotonic", "ratio_artifact_control",
}
CONFLICT_STATES = {
    "absence_contradicted_by_detected_band", "region_trend_semantic_mismatch",
    "region_trend_not_detected", "region_flat_structure_not_detected",
    "not_observed_on_qualified_record",
}
# Conservative source-carrier compatibility for ordinal L4 use. Unknown mappings
# remain unresolved and never boost a mineral/genetic source. This is not a
# mineral-identification rule; it only prevents unrelated Hunt triggers from
# being borrowed as source-specific mechanism support.
RULE_SOURCE_PATTERNS = {
    # Clark §3.1.3, Fig. 9: elemental S and HgS. A sulfate is not elemental S.
    "sulfur_conduction_edge": ("sulfur", "sulphur", "native sulfur", "elemental sulfur"),
    "cinnabar_conduction_edge": ("cinnabar",),
    "Cu2_crystal_field_band": ("cu2", "copper", "malachite", "azurite", "chalcopyrite"),
    "Ni2_crystal_field_triplet": ("ni2", "nickel"),
    "Fe2_distorted_octahedral_pair": ("fe2", "ferrous", "illite_imt1_fe_rich", "chlorite", "olivine", "pyroxene"),
    "AlOH_combination_pair": ("aloh", "muscovite", "illite", "kaolinite", "alunite", "pyrophyllite", "montmorillonite", "dickite"),
    "MgOH_combination_pair": ("mgoh", "chlorite", "serpentine", "talc", "sepiolite", "saponite"),
    "carbonate_CO3_five_band_group": ("co3", "carbonate", "calcite", "dolomite", "magnesite", "siderite", "malachite", "azurite"),
}


def hunt_source_compatibility(rule_id, source_label):
    source = str(source_label or "").lower()
    patterns = RULE_SOURCE_PATTERNS.get(rule_id)
    if not patterns:
        return {"compatible": False, "basis": "no_declared_source_carrier_compatibility"}
    normalized = FKG.normalize_identifier(source)
    if rule_id in {"sulfur_conduction_edge", "cinnabar_conduction_edge"}:
        compatible = normalized in {FKG.normalize_identifier(name) for name in patterns}
    else:
        compatible = any("_" + pattern + "_" in "_" + normalized + "_" for pattern in patterns)
    return {
        "compatible": compatible,
        "basis": "declared_source_carrier_map_v2" if compatible else "source_label_not_in_declared_carrier_scope",
    }


def region(feature):
    wavelength = feature.get("wavelength")
    if not isinstance(wavelength, (int, float)) or isinstance(wavelength, bool):
        parts = (feature.get("spectral_fingerprint") or {}).get("parts") or []
        if parts and isinstance(parts[0].get("left"), (int, float)) and isinstance(parts[0].get("right"), (int, float)):
            wavelength = (parts[0]["left"] + parts[0]["right"]) / 2
    if not isinstance(wavelength, (int, float)) or isinstance(wavelength, bool):
        return "unresolved_target_region"
    if wavelength < 0.7:
        return "UV_visible_electronic"
    if wavelength < 1.3:
        return "NIR_electronic"
    if wavelength < 1.6:
        return "OH_overtone_1p4"
    if wavelength < 1.85:
        return "combination_1p6_1p85"
    if wavelength < 2.05:
        return "molecular_water_1p9"
    if wavelength < 2.5:
        return "SWIR_vibrational"
    if wavelength < 3.0:
        return "extended_SWIR"
    return "MIR_optical_context"


def carrier_only_label(label):
    if FKG.PROCESS_LABEL.fullmatch(str(label or "")) or CARRIER_ONLY_LABEL.fullmatch(str(label or "")):
        return True
    compact = re.sub(r"[^a-z0-9]", "", str(label or "").lower())
    return compact in {
        "fe", "fe2", "fe3", "cu2", "ni2", "co2", "mn2", "cr3",
        "ree", "ff", "ch", "iron", "sulfur", "copper", "nickel", "cobalt",
        "electronic", "vibrational", "crystalfield", "chargetransfer", "ferelated",
    }


def source_memberships(sample, feature):
    if EE.scope(feature)["kind"] == "explicitly_unassigned":
        return []
    output = []
    for label in feature.get("attributions") or []:
        label = str(label).strip()
        if not label or carrier_only_label(label):
            continue
        output.append({
            "source_id": "attribution:" + FKG.normalize_identifier(label),
            "source_label": label,
            "source_kind": "expert_feature_attribution",
            "model_id": None,
        })
    curated = CMS.CURATED_MODELS.get(sample["entry"])
    if curated:
        combination = set(curated.get("diagnostic_combination") or [])
        if feature["uid"] in combination or combination.intersection(feature.get("sentence_ids") or []):
            output.append({
                "source_id": "model:" + curated["model_id"],
                "source_label": curated["model_id"],
                "source_kind": "expert_genetic_model",
                "model_id": curated["model_id"],
            })
    return output


def structural_units(sample, valid_features):
    """Union valid structural endpoints without inventing independence."""
    parent = {feature["uid"]: feature["uid"] for feature in valid_features}

    def find(uid):
        while parent[uid] != uid:
            parent[uid] = parent[parent[uid]]
            uid = parent[uid]
        return uid

    def union(left, right):
        if left not in parent or right not in parent:
            return
        left, right = find(left), find(right)
        if left != right:
            parent[right] = left

    valid_uids = set(parent)
    by_parent = collections.defaultdict(list)
    for feature in valid_features:
        uid = feature["uid"]
        specialist_parent = EE.structure_parent(sample, feature)
        if specialist_parent:
            union(uid, specialist_parent)
        declared_parent = feature.get("parent_uid")
        if declared_parent:
            by_parent[declared_parent].append(uid)
            union(uid, declared_parent)
        for component in feature.get("component_uids") or []:
            union(uid, component)
        for part in (feature.get("spectral_fingerprint") or {}).get("parts") or []:
            if part.get("source_uid"):
                union(uid, part["source_uid"])
        for relation_name in ("masking", "truncation_relation", "slope_break_relation"):
            relation = feature.get(relation_name) or {}
            if isinstance(relation, dict):
                for key, value in relation.items():
                    if key.endswith("_uid") and value in valid_uids:
                        union(uid, value)
    for siblings in by_parent.values():
        for sibling in siblings[1:]:
            union(siblings[0], sibling)
    groups = collections.defaultdict(list)
    for feature in valid_features:
        groups[find(feature["uid"])].append(feature["uid"])
    uid_to_unit = {}
    units = {}
    for root, uids in groups.items():
        unit_id = sample["entry"] + ":unit:" + min(uids)
        units[unit_id] = sorted(uids)
        for uid in uids:
            uid_to_unit[uid] = unit_id
    return uid_to_unit, units


def _joint_constraints(row, candidate, record, compatibility, source_label):
    """L4 is a project evidence policy. Leave Hunt candidates and L1-L3 intact."""
    rule_id = candidate["rule_id"]
    reasons = []
    if not compatibility["compatible"]:
        reasons.append(compatibility["basis"])
    if (candidate.get("declared_record") not in (None, record)
            or (candidate.get("measurement_scope") or {}).get("status") != "satisfied"
            or DD.hunt_record_observation(row["hunt_context"], rule_id, record)["state"] != "satisfied"):
        reasons.append("hunt_record_or_measurement_missing")
    if row.get("polarity") == "absent" or row.get("evaluation", {}).get("availability_downgrade_applied"):
        reasons.append("target_observation_not_available")
    guards = {g["rule_id"]: g for g in (row.get("clark_context") or {}).get("guards", [])}
    required = {"measurement_preconditions", "wavelength_axis_calibration_guard"}
    if rule_id in {"sulfur_conduction_edge", "cinnabar_conduction_edge"}:
        # A rising edge anywhere in a band/peak's neighbourhood is not its mechanism.
        if row.get("execution_type") != "edge_observation" or not any(
            r.get("record") == record and r.get("observation_qualified") is True
            for r in row.get("evaluation", {}).get("records", [])
        ):
            reasons.append("qualified_edge_on_trigger_required")
    else:
        required.add("continuum_division")
        if row.get("execution_type") != "band_observation" or not any(
            r.get("record") == record and r.get("status") == "ok" and r.get("position_compatible") is True
            for r in row.get("evaluation", {}).get("records", [])
        ):
            reasons.append("qualified_band_on_trigger_required")
    if rule_id in {"AlOH_combination_pair", "MgOH_combination_pair", "carbonate_CO3_five_band_group"}:
        if not (rule_id == "AlOH_combination_pair" and CSI.is_clay_source(source_label)
                and CSI.outside_aloh_cross_family_window(row, record)):
            required.add("band_2p3_cross_family_disambiguation")
    for name in sorted(required):
        guard = guards.get(name, {})
        if guard.get("status") != "satisfied" or not _guard_applies_to_record(guard, row, record):
            reasons.append("missing_on_record:" + name)
    # Limit only the extra mechanistic claim, never the reference or base observation.
    for name, guard in sorted(guards.items()):
        if name not in required and guard.get("status") in {"violated", "evidence_missing"}:
            reasons.append("clark_unresolved:" + name)
    return {
        "uid": row["identity"]["uid"], "record": record, "rule_id": rule_id,
        **compatibility, "required_clark_rules": sorted(required),
        "blocking_reasons": reasons, "joint_constraints_satisfied": not reasons,
    }


def _hunt_clark(native_rows, record, source_label):
    hunt_supported, competitions, unassigned = set(), set(), set()
    compatibility_rows = []
    clark_satisfied, clark_unassigned = set(), set()
    clark_states = collections.Counter()
    for row in native_rows:
        for candidate in (row.get("hunt_context") or {}).get("candidates") or []:
            compatible_records = set(candidate.get("compatible_records") or [])
            compatibility = hunt_source_compatibility(candidate["rule_id"], source_label)
            if candidate.get("state") in SUPPORTED_HUNT_STATES and record in compatible_records:
                compatibility_rows.append(_joint_constraints(row, candidate, record, compatibility, source_label))
                if compatibility["compatible"]:
                    hunt_supported.add(candidate["rule_id"])
                else:
                    unassigned.add(candidate["rule_id"])
            if candidate.get("state") in {"unresolved_competing_mechanisms", "unresolved_competing_record_states"} and compatibility["compatible"]:
                affected = candidate.get("competing_mechanism_records") or candidate.get("geometry_compatible_records")
                if not affected or record in affected:
                    competitions.add(candidate["rule_id"])
        for guard in (row.get("clark_context") or {}).get("guards") or []:
            clark_states[str(guard.get("status"))] += 1
            if guard.get("status") == "satisfied" and guard.get("rule_id") in CLARK_PHYSICAL_RULES:
                if _guard_applies_to_record(guard, row, record):
                    clark_satisfied.add(guard["rule_id"])
                else:
                    clark_unassigned.add(guard["rule_id"])
    return {
        "hunt_supported_rule_ids": sorted(hunt_supported),
        "hunt_unassigned_supported_rule_ids": sorted(unassigned),
        "hunt_source_compatibility_rows": compatibility_rows,
        "joint_hunt_clark_rule_ids": sorted({
            link["rule_id"] for link in compatibility_rows if link["joint_constraints_satisfied"]
        }),
        "hunt_competing_rule_ids": sorted(competitions),
        "clark_physical_satisfied_rule_ids": sorted(clark_satisfied),
        "clark_unassigned_satisfied_rule_ids": sorted(clark_unassigned),
        "clark_record_scope_enforced": True,
        "clark_guard_status_counts": dict(sorted(clark_states.items())),
        "hunt_rules_deduplicated_per_record": True,
        "unrelated_hunt_support_boosts_source_confidence": False,
        "clark_guards_are_constraints_not_votes": True,
    }


def _level(members, source_kind, hunt_clark):
    units = {member["unit_id"] for member in members}
    regions = {member["region"] for member in members}
    raw_count = len(members)
    if len(units) >= 2 and (len(regions) >= 2 or source_kind == "expert_genetic_model"):
        level = 3
    elif len(units) >= 2 or raw_count >= 2:
        level = 2
    else:
        level = 1
    if (
        level >= 3 and hunt_clark["joint_hunt_clark_rule_ids"]
        and not hunt_clark["hunt_competing_rule_ids"]
    ):
        level = 4
    return level


def evaluate_synergy(library, references, calibration_evaluations, native_evaluations):
    samples = {sample["entry"]: sample for sample in library["samples"]}
    features = {
        (sample["entry"], feature["uid"]): feature
        for sample in library["samples"] for feature in sample.get("features") or []
    }
    calibration = {
        (row["identity"]["entry"], row["identity"]["uid"]): row
        for row in calibration_evaluations
    }
    native = {
        (row["identity"]["entry"], row["identity"]["uid"]): row
        for row in native_evaluations
        if (row.get("identity") or {}).get("uid") is not None
    }
    reference_ids = [
        (row["identity"]["entry"], row["identity"]["uid"]) for row in references
    ]
    if len(reference_ids) != len(set(reference_ids)):
        raise ValueError("duplicate synergy reference identity")
    if set(reference_ids) != set(calibration):
        raise ValueError("synergy reference and calibration identities differ")
    for reference in references:
        key = (reference["identity"]["entry"], reference["identity"]["uid"])
        if key not in features:
            raise ValueError(f"noncurrent synergy reference: {key}")
        if reference.get("fingerprint_available_checkbox_checked", True) is not True:
            raise ValueError(f"unchecked synergy reference: {key}")
        if (reference.get("source_proposition") or {}).get("polarity", features[key].get("polarity")) != features[key].get("polarity"):
            raise ValueError(f"synergy polarity mismatch: {key}")
        if reference.get("expert_feature_validity") != "valid_spectral_feature" or reference.get("feature_validity_unresolved"):
            raise ValueError(f"invalid feature reference supplied to synergy: {key}")
        if reference.get("expert_semantic_validity") != "valid_expert_semantics" or reference.get("semantic_validity_unresolved"):
            raise ValueError(f"invalid semantic reference supplied to synergy: {key}")
        record = (reference.get("source_record") or {}).get("record")
        if not isinstance(record, str) or not record:
            raise ValueError(f"synergy source record missing: {key}")
        feature_record = (features[key].get("source") or {}).get("record")
        mapping_basis = reference["source_record"].get("record_mapping_basis", "feature_source_record")
        if feature_record and feature_record != record:
            raise ValueError(f"synergy source record mismatch: {key}")
        if not feature_record and mapping_basis != "single_card_record_from_saved_fingerprint_curve_0":
            raise ValueError(f"unresolved synergy source record mapping: {key}")
    references_by_sample = collections.defaultdict(list)
    for reference in references:
        references_by_sample[reference["identity"]["entry"]].append(reference)
    source_groups = collections.defaultdict(list)
    ungrouped, absent, scoped = [], [], []
    clay_units = {}
    for entry, rows in references_by_sample.items():
        sample = samples[entry]
        valid_features = [features[(entry, row["identity"]["uid"])] for row in rows]
        uid_to_unit, _ = structural_units(sample, valid_features)
        clay_units.update({(entry, uid): unit for uid, unit in uid_to_unit.items()})
        for reference in rows:
            key = (entry, reference["identity"]["uid"])
            feature = features[key]
            if feature.get("polarity") != "present":
                absent.append({"entry": entry, "uid": feature["uid"]})
                continue
            scope = EE.scope(feature)
            if not scope["source_support_allowed"]:
                scoped.append({"entry": entry, "uid": feature["uid"], "attribution_scope": scope})
            memberships = source_memberships(sample, feature)
            if not memberships:
                ungrouped.append({"entry": entry, "uid": feature["uid"]})
            for membership in memberships:
                group_key = (entry, membership["source_id"])
                source_groups[group_key].append({
                    "entry": entry, "uid": feature["uid"],
                    "record": reference["source_record"]["record"],
                    "region": region(feature),
                    "attribution_scope": scope,
                    "specialist_parent_uid": EE.structure_parent(sample, feature),
                    "unit_id": uid_to_unit[feature["uid"]],
                    "source_kind": membership["source_kind"],
                    "source_label": membership["source_label"],
                    "model_id": membership["model_id"],
                    "calibration_class": calibration[key]["calibration_class"],
                    "declared_record_state": calibration[key]["declared_record_state"],
                    "algorithmic_replay_concordant": not calibration[key]["algorithmic_replay_unresolved"],
                    "conflict": calibration[key]["declared_record_state"] in CONFLICT_STATES,
                    "expert_feature_validity": reference["expert_feature_validity"],
                    "expert_semantic_validity": reference["expert_semantic_validity"],
                })
    clay_records = CSI.evaluate_records(references, clay_units, native, calibration)
    groups = []
    for (entry, source_id), members in sorted(source_groups.items()):
        source_kind = members[0]["source_kind"]
        source_label = members[0]["source_label"]
        source_label_aliases = sorted({member["source_label"] for member in members})
        by_record = collections.defaultdict(list)
        for member in members:
            by_record[member["record"]].append(member)
        record_rows = []
        for record, record_members in sorted(by_record.items()):
            supporting = [m for m in record_members if m["attribution_scope"]["source_support_allowed"]]
            native_rows = [native[(entry, member["uid"])] for member in supporting if (entry, member["uid"]) in native]
            framework = _hunt_clark(native_rows, record, source_label)
            clay = CSI.decide(source_label, [m["uid"] for m in supporting], clay_records.get((entry, record), {}))
            CSI.constrain_links(framework, clay)
            framework["clay_structural_decision"] = clay
            level = _level(supporting, source_kind, framework)
            conflicts = [member["uid"] for member in supporting if member["conflict"]]
            if conflicts:
                level = min(level, 1)
            record_rows.append({
                "record": record,
                "level": level,
                "level_label": LEVELS[level],
                "fingerprint_count": len(record_members),
                "supporting_uids": sorted(m["uid"] for m in supporting),
                "supporting_unit_count": len({m["unit_id"] for m in supporting}),
                "unresolved_source_uids": sorted(m["uid"] for m in record_members
                                                 if not m["attribution_scope"]["source_support_allowed"]),
                "source_evidence_state": "attributed_candidates" if supporting else "alternatives_only",
                "model_role_coverage": EE.model_coverage(
                    CMS.CURATED_MODELS.get(entry) if source_kind == "expert_genetic_model" else None,
                    record_members, {m["uid"]: features[entry, m["uid"]] for m in record_members}),

                "evidence_unit_count": len({member["unit_id"] for member in record_members}),
                "evidence_unit_ids": sorted({member["unit_id"] for member in record_members}),
                "region_ids": sorted({member["region"] for member in record_members}),
                "member_uids": sorted(member["uid"] for member in record_members),
                "members": [
                    {
                        "uid": member["uid"], "record": member["record"],
                        "unit_id": member["unit_id"], "region": member["region"],
                        "attribution_scope": member["attribution_scope"],
                        "specialist_parent_uid": member["specialist_parent_uid"],
                        "calibration_class": member["calibration_class"],
                        "declared_record_state": member["declared_record_state"],
                        "algorithmic_replay_concordant": member["algorithmic_replay_concordant"],
                        "expert_feature_validity": member["expert_feature_validity"],
                        "expert_semantic_validity": member["expert_semantic_validity"],
                    }
                    for member in sorted(record_members, key=lambda item: item["uid"])
                ],
                "algorithmic_replay_concordant_uids": sorted(member["uid"] for member in record_members if member["algorithmic_replay_concordant"]),
                "algorithmic_replay_unresolved_uids": sorted(member["uid"] for member in record_members if not member["algorithmic_replay_concordant"]),
                "expert_algorithmic_conflict_uids": conflicts,
                **framework,
                "same_record_structured_units": True,
                "independent_evidence_established": False,
            })
        best_level = max(row["level"] for row in record_rows)
        best_records = [row for row in record_rows if row["level"] == best_level]
        best = best_records[0]
        group = {
            "schema": SCHEMA,
            "entry": entry,
            "source_id": source_id,
            "source_label": source_label,
            "source_label_aliases": source_label_aliases,
            "source_kind": source_kind,
            "model_id": members[0]["model_id"],
            "overall_genetic_confidence": {
                "level": best_level,
                "label": LEVELS[best_level],
                "scale": "L1-L4 ordinal expert-valid evidence synergy",
                "is_statistical_confidence": False,
                "posterior_probability": None,
            },
            "candidate_state": ("alternative_source_unresolved" if not any(r["supporting_uids"] for r in record_rows)
                                else "genetic_candidate_synergistically_supported_not_confirmed" if best_level >= 2
                                else "single_fingerprint_genetic_candidate"),
            "selected_record": best["record"],
            "selected_clay_structural_state": best["clay_structural_decision"]["state"],
            "selected_record_fingerprint_count": best["fingerprint_count"],
            "selected_record_evidence_unit_count": best["evidence_unit_count"],
            "selected_record_region_ids": best["region_ids"],
            "selected_record_member_uids": best["member_uids"],
            "records": record_rows,
            "record_aggregation": "maximum ordinal level; tied records retained without adding support",
            "cross_record_support_added": False,
            "multi_source_memberships_not_independent": True,
            "algorithmic_replay_unresolved_does_not_invalidate_expert_reference": True,
            "mineral_identity_proven": False,
            "genetic_origin_proven": False,
            "external_validation": False,
            "writeback_eligible": False,
        }
        groups.append(group)
    level_counts = collections.Counter(group["overall_genetic_confidence"]["level"] for group in groups)
    summary = {
        "schema": SCHEMA,
        "library_revision": library["version_control"]["revision"],
        "valid_reference_count": len(references),
        "unique_grouped_fingerprint_count": len({(member["entry"], member["uid"]) for members in source_groups.values() for member in members}),
        "source_membership_count": sum(len(members) for members in source_groups.values()),
        "genetic_source_group_count": len(groups),
        "attribution_group_count": sum(group["source_kind"] == "expert_feature_attribution" for group in groups),
        "carrier_only_labels_form_mineral_source_groups": False,
        "normalized_case_and_valence_aliases_preserved": True,
        "expert_genetic_model_group_count": sum(group["source_kind"] == "expert_genetic_model" for group in groups),
        "attribution_scope_restrictions": sorted(scoped, key=lambda m: (m["entry"], m["uid"])),
        "restricted_source_feature_count": len(scoped),
        "alternative_source_assignments_are_joint_support": False,
        "ungrouped_valid_present_features": ungrouped,
        "valid_absent_features_kept_as_constraints": absent,
        "overall_level_counts": {str(level): level_counts[level] for level in sorted(LEVELS)},
        "synergistic_group_count": sum(group["overall_genetic_confidence"]["level"] >= 2 for group in groups),
        "multi_region_or_model_group_count": sum(group["overall_genetic_confidence"]["level"] >= 3 for group in groups),
        "Hunt_Clark_constrained_group_count": sum(group["overall_genetic_confidence"]["level"] == 4 for group in groups),
        "multi_record_group_count": sum(len(group["records"]) > 1 for group in groups),
        "same_record_combination_only": True,
        "input_feature_and_semantic_validity_required": True,
        "member_unit_region_replay_trace_preserved": True,
        "clark_record_scope_enforced": True,
        "cross_record_replication_is_support_increment": False,
        "parent_shoulder_ratio_components_are_independent": False,
        "hunt_rule_repetition_is_additional_support": False,
        "unrelated_hunt_support_boosts_source_confidence": False,
        "clark_guard_count_is_support_score": False,
        "L4_policy": "Hunt_Clark_same_uid_record_and_independent_pair_for_clay_OH_v3",
        "clay_record_count": len(clay_records),
        "clay_profile_count": len(CSI.PROFILES),
        "clay_nir_pair_count": sum(len(r["nir_pairs"]) for r in clay_records.values()),
        "clay_record_decisions": dict(sorted(collections.Counter(
            row["clay_structural_decision"]["state"] for g in groups for row in g["records"]
        ).items())),
        "clay_independent_MIR_NIR_witnesses": sum(
            len(rel["witnesses"]) for r in clay_records.values() for rel in r["mir_nir_relations"]
        ),
        "algorithmic_replay_unresolved_invalidates_expert_reference": False,
        "ordinal_confidence_is_probability": False,
        "mineralogical_accuracy_estimated": False,
        "external_validation": False,
        "main_library_modified": False,
        "writeback_eligible": False,
    }
    return {"schema": SCHEMA, "groups": groups, "summary": summary, "clay_records": list(clay_records.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--run-dir", type=Path, default=ROOT / "reports" / "corpus_reasoning_20261230_valid_fingerprints_semantics")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    library = json.loads(args.library.read_text(encoding="utf-8"))
    references = json.loads((args.run_dir / "calibration_references.json").read_text(encoding="utf-8"))
    calibration = json.loads((args.run_dir / "calibration_evaluations.json").read_text(encoding="utf-8"))
    native = json.loads((args.run_dir / "native_evaluations.json").read_text(encoding="utf-8"))
    result = evaluate_synergy(library, references, calibration, native)
    args.out.mkdir(parents=True, exist_ok=False)
    for name in ("groups", "summary", "clay_records"):
        (args.out / f"{name}.json").write_text(json.dumps(result[name], ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
