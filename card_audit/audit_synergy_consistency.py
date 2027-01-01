#!/usr/bin/env python3
"""Independent consistency audit for expert-valid genetic synergy outputs."""
import argparse
import collections
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import clay_structural_inference as CSI
import expert_evidence as EE
import card_mechanism_synthesis as CMS
import fingerprint_knowledge_graph as FKG
from synergistic_reasoning import carrier_only_label, CONFLICT_STATES, LEVELS

SCHEMA = "synergy-consistency-independent-audit/1.1"


def region(feature):
    value = feature.get("wavelength")
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        parts = (feature.get("spectral_fingerprint") or {}).get("parts") or []
        if parts and all(isinstance(parts[0].get(key), (int, float)) for key in ("left", "right")):
            value = (parts[0]["left"] + parts[0]["right"]) / 2
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return "unresolved_target_region"
    bounds = [
        (0.7, "UV_visible_electronic"), (1.3, "NIR_electronic"),
        (1.6, "OH_overtone_1p4"), (1.85, "combination_1p6_1p85"),
        (2.05, "molecular_water_1p9"), (2.5, "SWIR_vibrational"),
        (3.0, "extended_SWIR"),
    ]
    for upper, label in bounds:
        if value < upper:
            return label
    return "MIR_optical_context"


def components(sample, valid_features, with_specialists=False):
    parent = {feature["uid"]: feature["uid"] for feature in valid_features}

    def root(uid):
        if parent[uid] != uid:
            parent[uid] = root(parent[uid])
        return parent[uid]

    def join(a, b):
        if a in parent and b in parent:
            a, b = root(a), root(b)
            if a != b:
                parent[b] = a

    siblings = collections.defaultdict(list)
    for feature in valid_features:
        uid = feature["uid"]
        if with_specialists:
            join(uid, EE.SPECIALIST_PARENTS.get((sample["entry"], uid), (None,))[0])
        declared_parent = feature.get("parent_uid")
        if declared_parent:
            siblings[declared_parent].append(uid)
            join(uid, declared_parent)
        for child in feature.get("component_uids") or []:
            join(uid, child)
        for part in (feature.get("spectral_fingerprint") or {}).get("parts") or []:
            if part.get("source_uid"):
                join(uid, part["source_uid"])
        for name in ("masking", "truncation_relation", "slope_break_relation"):
            relation = feature.get(name) or {}
            if isinstance(relation, dict):
                for key, value in relation.items():
                    if key.endswith("_uid") and value in parent:
                        join(uid, value)
    for rows in siblings.values():
        for uid in rows[1:]:
            join(rows[0], uid)
    return {uid: root(uid) for uid in parent}


def applies(guard, native_row, record):
    reviews = guard.get("record_evidence_review")
    if isinstance(reviews, list) and reviews:
        return any(row.get("record") == record and row.get("satisfied") and not row.get("missing") for row in reviews)
    pairs = guard.get("pair_records")
    if isinstance(pairs, list) and pairs:
        return any(row.get("record") == record and (
            row.get("water_present_supported") or row.get("hydroxyl_only_candidate")
            or row.get("qualified_absorption_pair")
        ) for row in pairs)
    records = (native_row.get("evaluation") or {}).get("records") or []
    return len(records) == 1 and records[0].get("record") == record


def verify_joint_links(row, native_rows, clay=None):
    """Reconstruct record-local prerequisites from raw Clark and Hunt traces."""
    record = row["record"]
    by_uid = {n["identity"]["uid"]: n for n in native_rows}
    valid = set()
    for link in row.get("hunt_source_compatibility_rows", []):
        if not link.get("joint_constraints_satisfied"):
            continue
        uid, rid = link.get("uid"), link.get("rule_id")
        native = by_uid.get(uid, {})
        if link.get("record") != record or link.get("blocking_reasons") or not link.get("compatible"):
            return False
        if rid not in row["hunt_supported_rule_ids"] or native.get("polarity") == "absent":
            return False
        if native.get("evaluation", {}).get("availability_downgrade_applied"):
            return False
        candidates = (native.get("hunt_context") or {}).get("candidates", [])
        if not any(c.get("rule_id") == rid and record in c.get("compatible_records", [])
                   and c.get("state") in {"candidate_supported_not_confirmed", "weak_candidate_supported_not_confirmed"}
                   and c.get("declared_record") in (None, record)
                   and c.get("measurement_scope", {}).get("status") == "satisfied"
                   and any(r.get("record") == record and r.get("B_availability_state") == "satisfied"
                           and r.get("state") == "candidate_supported_not_confirmed" for r in c.get("records", []))
                   for c in candidates):
            return False
        guards = {g["rule_id"]: g for g in native.get("clark_context", {}).get("guards", [])}
        required = {"measurement_preconditions", "wavelength_axis_calibration_guard"}
        if rid in {"sulfur_conduction_edge", "cinnabar_conduction_edge"}:
            if native.get("execution_type") != "edge_observation" or not any(
                r.get("record") == record and r.get("observation_qualified") is True
                for r in native.get("evaluation", {}).get("records", [])
            ):
                return False
        else:
            if native.get("execution_type") != "band_observation" or not any(
                r.get("record") == record and r.get("status") == "ok" and r.get("position_compatible") is True
                for r in native.get("evaluation", {}).get("records", [])
            ):
                return False
            required.add("continuum_division")
        if rid in {"AlOH_combination_pair", "MgOH_combination_pair", "carbonate_CO3_five_band_group"}:
            applies_to_clay = clay and clay["applies"] and rid in CSI.OH_RULES
            if applies_to_clay:
                eligible = {c["profile"] for c in clay["nir_candidates"]
                            if not c["blocking_reasons"] and not c["competing_profiles"]
                            and len(set(c["units"])) == len(set(c["uids"])) == 2
                            and set(c["uids"]) <= set(row["member_uids"])
                            and c["uids"][1] == uid and c["carrier"] + "_combination_pair" == rid}
                if not eligible or sorted(eligible) != link.get("clay_profiles"):
                    return False
            if not (applies_to_clay and rid == "AlOH_combination_pair" and
                    CSI.outside_aloh_cross_family_window(native, record)):
                required.add("band_2p3_cross_family_disambiguation")
        if any(g.get("status") in {"violated", "evidence_missing"} for g in guards.values()):
            return False
        if any(guards.get(name, {}).get("status") != "satisfied"
               or not applies(guards[name], native, record) for name in required):
            return False
        valid.add(rid)
    return sorted(valid) == row.get("joint_hunt_clark_rule_ids")


def audit(library, references, calibrations, native_evaluations, groups, summary, clay_records=None):
    samples = {sample["entry"]: sample for sample in library["samples"]}
    features = {(sample["entry"], feature["uid"]): feature for sample in library["samples"] for feature in sample.get("features") or []}
    refs = {(row["identity"]["entry"], row["identity"]["uid"]): row for row in references}
    cal = {(row["identity"]["entry"], row["identity"]["uid"]): row for row in calibrations}
    native = {(row["identity"]["entry"], row["identity"]["uid"]): row for row in native_evaluations}
    issues = []

    def add(code, entry=None, source=None, record=None, detail=None):
        issues.append({"code": code, "entry": entry, "source": source, "record": record, "detail": detail})

    if len(refs) != len(references):
        add("duplicate_reference_identity")
    if set(refs) != set(cal):
        add("reference_calibration_identity_mismatch")
    for key, ref in refs.items():
        if ref.get("expert_feature_validity") != "valid_spectral_feature" or ref.get("expert_semantic_validity") != "valid_expert_semantics":
            add("invalid_input_reference", *key)
        if key not in features:
            add("noncurrent_reference", *key)
    scoped = summary.get("schema") == "expert-valid-genetic-synergy/1.3"
    if scoped:
        restrictions = []
        for (entry, uid), ref in sorted(refs.items()):
            feature = features.get((entry, uid), {})
            scope = EE.scope(feature)
            if ref.get("fingerprint_available_checkbox_checked", True) is not True:
                add("unchecked_reference", entry, detail=uid)
            if feature.get("polarity") == "present" and not scope["source_support_allowed"]:
                restrictions.append({"entry": entry, "uid": uid, "attribution_scope": scope})
        if (summary.get("attribution_scope_restrictions") != restrictions or
                summary.get("restricted_source_feature_count") != len(restrictions)):
            add("attribution_restrictions_mismatch")
    component_maps = {}
    for entry, sample in samples.items():
        valid_features = [features[(ref["identity"]["entry"], ref["identity"]["uid"])] for ref in references if ref["identity"]["entry"] == entry]
        if valid_features:
            component_maps[entry] = components(sample, valid_features, scoped)
    check_clay = scoped or summary.get("schema") == "expert-valid-genetic-synergy/1.2"
    if check_clay:
        unit_map = {}
        for entry, uid_roots in component_maps.items():
            partitions = collections.defaultdict(list)
            for uid, root in uid_roots.items():
                partitions[root].append(uid)
            for members in partitions.values():
                for uid in members:
                    unit_map[entry, uid] = entry + ":unit:" + min(members)
        expected = CSI.evaluate_records(references, unit_map, native, cal)
        if clay_records is not None and clay_records != list(expected.values()):
            add("clay_record_trace_mismatch")
        if (summary.get("clay_record_count") != len(expected) or
                summary.get("clay_nir_pair_count") != sum(len(r["nir_pairs"]) for r in expected.values()) or
                summary.get("clay_profile_count") != len(CSI.PROFILES) or
                summary.get("clay_independent_MIR_NIR_witnesses") != sum(
                    len(rel["witnesses"]) for r in expected.values() for rel in r["mir_nir_relations"])):
            add("clay_summary_mismatch")
        decisions = collections.Counter()
    grouped_ids = set()
    level_counts = collections.Counter()
    for group in groups:
        entry, source_id = group["entry"], group["source_id"]
        level_counts[group["overall_genetic_confidence"]["level"]] += 1
        if group["overall_genetic_confidence"]["level"] != max(row["level"] for row in group["records"]):
            add("overall_level_not_record_max", entry, source_id)
        if group["cross_record_support_added"]:
            add("cross_record_support_added", entry, source_id)
        if group["overall_genetic_confidence"]["posterior_probability"] is not None:
            add("posterior_probability_computed", entry, source_id)
        if group["mineral_identity_proven"] or group["genetic_origin_proven"]:
            add("H_confirmation_overclaim", entry, source_id)
        for row in group["records"]:
            record = row["record"]
            members = row.get("members") or []
            if len(members) != row["fingerprint_count"] or set(member["uid"] for member in members) != set(row["member_uids"]):
                add("member_trace_incomplete", entry, source_id, record)
            if len(set(member["unit_id"] for member in members)) != row["evidence_unit_count"]:
                add("unit_count_mismatch", entry, source_id, record)
            if set(member["region"] for member in members) != set(row["region_ids"]):
                add("region_trace_mismatch", entry, source_id, record)
            for member in members:
                uid = member["uid"]
                key = (entry, uid)
                grouped_ids.add(key)
                if key not in refs or key not in features:
                    add("group_member_not_valid_current", entry, source_id, record, uid)
                    continue
                ref, feature = refs[key], features[key]
                if feature.get("polarity") != "present":
                    add("absent_feature_used_as_positive_support", entry, source_id, record, uid)
                if member["record"] != record or ref["source_record"]["record"] != record:
                    add("member_record_mismatch", entry, source_id, record, uid)
                if member["region"] != region(feature):
                    add("member_region_mismatch", entry, source_id, record, uid)
                expected_replay = not cal[key]["algorithmic_replay_unresolved"]
                if member["algorithmic_replay_concordant"] != expected_replay:
                    add("member_replay_state_mismatch", entry, source_id, record, uid)
                if group["source_kind"] == "expert_feature_attribution":
                    expected_id = "attribution:" + FKG.normalize_identifier(group["source_label"])
                    normalized_labels = {FKG.normalize_identifier(label) for label in feature.get("attributions") or []}
                    if source_id != expected_id or FKG.normalize_identifier(group["source_label"]) not in normalized_labels:
                        add("attribution_membership_unfounded", entry, source_id, record, uid)
                    if carrier_only_label(group["source_label"]) and (
                            scoped or FKG.normalize_identifier(group["source_label"]) != "fe_related"):
                        add("carrier_only_source_group", entry, source_id, record, uid)
                else:
                    curated = CMS.CURATED_MODELS.get(entry) or {}
                    combination = set(curated.get("diagnostic_combination") or [])
                    if source_id != "model:" + curated.get("model_id") or not (uid in combination or combination.intersection(feature.get("sentence_ids") or [])):
                        add("model_membership_unfounded", entry, source_id, record, uid)
            # Independent connected components must induce exactly the same unit partition.
            for left in members:
                for right in members:
                    if left["uid"] >= right["uid"]:
                        continue
                    expected_same = component_maps[entry][left["uid"]] == component_maps[entry][right["uid"]]
                    actual_same = left["unit_id"] == right["unit_id"]
                    if expected_same != actual_same:
                        add("structural_unit_partition_mismatch", entry, source_id, record, [left["uid"], right["uid"]])
            if scoped:
                supporting = []
                for m in members:
                    f = features[entry, m["uid"]]
                    scope = EE.scope(f)
                    if (scope != m.get("attribution_scope") or scope["kind"] == "explicitly_unassigned" or
                            EE.structure_parent(samples[entry], f) != m.get("specialist_parent_uid")):
                        add("member_expert_scope_mismatch", entry, source_id, record, m["uid"])
                    if scope["source_support_allowed"]:
                        supporting.append(m)
                covered = EE.model_coverage(
                    CMS.CURATED_MODELS.get(entry) if group["source_kind"] == "expert_genetic_model" else None,
                    supporting, {m["uid"]: features[entry, m["uid"]] for m in supporting})
                ids = sorted(m["uid"] for m in supporting)
                if (row.get("supporting_uids") != ids or row.get("supporting_unit_count") != len({m["unit_id"] for m in supporting})
                        or row.get("unresolved_source_uids") != sorted(set(row["member_uids"]) - set(ids))
                        or row.get("model_role_coverage") != covered
                        or any(link.get("uid") not in ids for link in row["hunt_source_compatibility_rows"])):
                    add("source_support_scope_mismatch", entry, source_id, record)
                members = supporting
            native_rows = [native[(entry, member["uid"])] for member in members]
            for rule_id in row["hunt_supported_rule_ids"]:
                if rule_id == "sulfur_conduction_edge" and FKG.normalize_identifier(group["source_label"]) not in {
                    "sulfur", "sulphur", "native_sulfur", "elemental_sulfur"
                }:
                    add("elemental_sulfur_source_mismatch", entry, source_id, record)
                found = False
                for native_row in native_rows:
                    for candidate in (native_row.get("hunt_context") or {}).get("candidates") or []:
                        if candidate["rule_id"] == rule_id and candidate.get("state") in {"candidate_supported_not_confirmed", "weak_candidate_supported_not_confirmed"} and record in (candidate.get("compatible_records") or []):
                            found = True
                if not found:
                    add("Hunt_support_not_on_record", entry, source_id, record, rule_id)
                compatibility = [item for item in row["hunt_source_compatibility_rows"] if item["rule_id"] == rule_id and item.get("compatible")]
                if not compatibility:
                    add("Hunt_source_compatibility_missing", entry, source_id, record, rule_id)
            for rule_id in row["clark_physical_satisfied_rule_ids"]:
                if not any(
                    guard.get("rule_id") == rule_id and guard.get("status") == "satisfied" and applies(guard, native_row, record)
                    for native_row in native_rows for guard in (native_row.get("clark_context") or {}).get("guards") or []
                ):
                    add("Clark_support_not_on_record", entry, source_id, record, rule_id)
            units = {member["unit_id"] for member in members}
            regions = {member["region"] for member in members}
            conflicts = any(member["declared_record_state"] in CONFLICT_STATES for member in members)
            if len(units) >= 2 and (len(regions) >= 2 or group["source_kind"] == "expert_genetic_model"):
                expected_level = 3
            elif len(units) >= 2 or len(members) >= 2:
                expected_level = 2
            else:
                expected_level = 1
            if summary.get("schema") == "expert-valid-genetic-synergy/1.0":
                joint = row["hunt_supported_rule_ids"] and row["clark_physical_satisfied_rule_ids"]
            else:
                clay = None
                if check_clay:
                    clay = CSI.decide(group["source_label"], [m["uid"] for m in members],
                                      expected.get((entry, record), {}))
                    decisions[clay["state"]] += 1
                    if row.get("clay_structural_decision") != clay:
                        add("clay_source_decision_mismatch", entry, source_id, record)
                    if group["selected_record"] == record and group.get("selected_clay_structural_state") != clay["state"]:
                        add("clay_selected_state_mismatch", entry, source_id, record)
                valid_links = verify_joint_links(row, native_rows, clay)
                if not valid_links:
                    add("invalid_joint_constraints", entry, source_id, record)
                joint = valid_links and row.get("joint_hunt_clark_rule_ids")
            if expected_level >= 3 and joint and not row["hunt_competing_rule_ids"]:
                expected_level = 4
            if conflicts:
                expected_level = 1
            if row["level"] != expected_level or row["level_label"] != LEVELS[expected_level]:
                add("record_level_derivation_mismatch", entry, source_id, record, {"expected": expected_level, "actual": row["level"]})
    ungrouped = {(row["entry"], row["uid"]) for row in summary["ungrouped_valid_present_features"]}
    absent = {(row["entry"], row["uid"]) for row in summary["valid_absent_features_kept_as_constraints"]}
    if grouped_ids & ungrouped or grouped_ids & absent or ungrouped & absent:
        add("coverage_partitions_overlap")
    if grouped_ids | ungrouped | absent != set(refs):
        add("coverage_partitions_incomplete", detail={"missing": sorted(set(refs) - (grouped_ids | ungrouped | absent))})
    if check_clay and dict(decisions) != summary.get("clay_record_decisions"):
        add("clay_decision_counts_mismatch")
    if len(groups) != summary["genetic_source_group_count"]:
        add("group_count_summary_mismatch")
    if {str(key): level_counts[key] for key in sorted(LEVELS)} != summary["overall_level_counts"]:
        add("level_count_summary_mismatch")
    if len(grouped_ids) != summary["unique_grouped_fingerprint_count"]:
        add("unique_grouped_summary_mismatch")
    errors = len(issues)
    result = {
        "schema": SCHEMA,
        "library_revision": library["version_control"]["revision"],
        "valid_input_references": len(refs),
        "groups_checked": len(groups),
        "records_checked": sum(len(group["records"]) for group in groups),
        "member_trace_rows_checked": sum(len(row.get("members") or []) for group in groups for row in group["records"]),
        "unique_grouped_fingerprints": len(grouped_ids),
        "ungrouped_valid_features": len(ungrouped),
        "absent_constraints": len(absent),
        "level_counts": dict(sorted(level_counts.items())),
        "issue_counts": dict(sorted(collections.Counter(issue["code"] for issue in issues).items())),
        "error_count": errors,
        "completeness_pass": not any(issue["code"] in {"coverage_partitions_overlap", "coverage_partitions_incomplete", "member_trace_incomplete", "group_member_not_valid_current"} for issue in issues),
        "consistency_pass": errors == 0,
        "same_record_Hunt_Clark_scope_pass": not any(issue["code"] in {"Hunt_support_not_on_record", "Clark_support_not_on_record", "invalid_joint_constraints", "elemental_sulfur_source_mismatch"} for issue in issues),
        "structural_unit_partition_pass": not any(issue["code"] == "structural_unit_partition_mismatch" for issue in issues),
        "confidence_is_probability": False,
        "external_validation": False,
        "main_library_modified": False,
    }
    return {"summary": result, "issues": issues}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    load = lambda name: json.loads((args.run_dir / name).read_text(encoding="utf-8"))
    summary = load("synergy_summary.json")
    result = audit(
        json.loads(args.library.read_text(encoding="utf-8")),
        load("calibration_references.json"), load("calibration_evaluations.json"),
        load("native_evaluations.json"), load("synergy_groups.json"), summary,
        load("synergy_clay_records.json") if summary["schema"] in {"expert-valid-genetic-synergy/1.2", "expert-valid-genetic-synergy/1.3"} else None,
    )
    args.out.mkdir(parents=True, exist_ok=False)
    for name, value in result.items():
        (args.out / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
