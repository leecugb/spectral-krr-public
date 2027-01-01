"""Reproduce the clay decisions, mask only the IR input and compare to the previous run."""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import clay_ir_reasoning as CIR
import synergistic_reasoning as SR
from card_audit.audit_synergy_consistency import audit as check


def read(path):
    return json.loads(path.read_bytes())


def unique(rows):
    indexed = {(r["identity"]["entry"], r["identity"]["uid"]): r for r in rows}
    if len(indexed) != len(rows):
        raise ValueError("duplicate identity")
    return indexed


def records(groups):
    return {(g["entry"], g["source_id"], r["record"]): (g, r)
            for g in groups for r in g["records"]}


def pack(iterable):
    return " | ".join(str(i) for i in iterable)


def csv_output(path, rows):
    if not rows:
        return
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def audit(run, before, out, library_path=ROOT / "sample_parse_library.json"):
    summary = read(run / "summary.json")
    library = read(library_path)
    refs = read(run / "calibration_references.json")
    cal = read(run / "calibration_evaluations.json")
    native = read(run / "native_evaluations.json")
    index = unique(native)
    checked = unique(refs)
    ref_hash = hashlib.sha256(json.dumps(refs, ensure_ascii=False, sort_keys=True,
                                         separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    if not (summary["official_full_record_reasoning"] and not summary["native_feature_errors"]
            and summary["library_revision"] == library["version_control"]["revision"]
            and ref_hash == summary["expert_calibration_baseline_sha256"]
            and ref_hash == read(before / "summary.json")["expert_calibration_baseline_sha256"]
            and refs == read(before / "calibration_references.json")
            and checked.keys() == unique(cal).keys() and checked.keys() <= index.keys()
            and all(r["fingerprint_available_checkbox_checked"] is True for r in refs)):
        raise ValueError("previous and current checked scopes or official inputs differ")

    def replay(rows):
        return SR.evaluate_synergy(library, refs, cal, rows)

    on = replay(native)
    for k in ("groups", "summary", "clay_records"):
        if on[k] != read(run / ("synergy_" + k + ".json")):
            raise ValueError("stale output: " + k)
    verified = check(library, refs, cal, native, on["groups"], on["summary"], on["clay_records"])
    if verified["issues"]:
        raise ValueError(verified["issues"][:3])
    # Masking is an ablation of the input only. Keep the same admission policy.
    masked = [{k: v for k, v in r.items() if k not in {"clay_ir_context", "clay_ir_registry_sha256"}}
              for r in native]
    off = replay(masked)
    if off["clay_records"] or off["summary"]["clay_nir_pair_count"]:
        raise ValueError("masked replay unexpectedly generated clay evidence")
    previous = unique(read(before / "native_evaluations.json"))
    stripped = unique(masked)
    if previous.keys() != stripped.keys():
        raise ValueError("native feature scope changed")
    native_diffs = Counter(k for key, r in stripped.items() for k in set(r) | set(previous[key])
                           if k not in {"clay_ir_context", "clay_ir_registry_sha256"}
                           and r.get(k) != previous[key].get(k))
    del previous, stripped
    old = records(read(before / "synergy_groups.json"))
    actual, control = records(on["groups"]), records(off["groups"])
    scoped = on["schema"] == "expert-valid-genetic-synergy/1.3"
    removed = sorted(old.keys() - actual.keys())
    if (actual.keys() - old.keys() or actual.keys() != control.keys()
            or removed and (not scoped or any(k[1] != "attribution:fe_related" for k in removed))):
        raise ValueError("unexpected source or record partition change")
    no_source = {(r["entry"], r["uid"]) for r in on["summary"].get("attribution_scope_restrictions", [])
                 if r["attribution_scope"]["kind"] == "explicitly_unassigned"}
    trace = {(r["entry"], r["record"]): r for r in on["clay_records"]}
    review, candidates, obs_rows = [], [], []
    group_changes, decision_changes, off_level_changes = set(), 0, 0
    causes = Counter()
    for key, (group, row) in actual.items():
        entry, source_id, record = key
        previous_group, prev = old[key]
        _, masked_row = control[key]
        previous_uids = [u for u in prev["member_uids"] if (entry, u) not in no_source]
        if previous_uids != row["member_uids"] or masked_row["member_uids"] != row["member_uids"]:
            raise ValueError("source members changed")
        if previous_group["overall_genetic_confidence"]["level"] != group["overall_genetic_confidence"]["level"]:
            group_changes.add((entry, source_id))
        decision = row["clay_structural_decision"]
        state = decision["state"]
        masked_state = masked_row["clay_structural_decision"]["state"]
        decision_changes += state != masked_state
        off_level_changes += row["level"] != masked_row["level"]
        if not decision["applies"]:
            continue
        base = {"样本": entry, "来源": group["source_label"], "来源编号": source_id, "声明记录": record,
                "原等级": prev["level"], "本轮等级": row["level"], "屏蔽黏土输入": masked_state,
                "结构判断": state, "中红外检验": decision["mir_state"],
                "八面体类型假设": decision["site_class_hypothesis"] or ""}
        review.append(dict(base, 专家指纹=pack(row["member_uids"]), 结构候选数=len(decision["nir_candidates"])))
        observations = {o["uid"]: o for o in trace.get((entry, record), {}).get("observations", [])}
        causes.update({s for c in decision["nir_candidates"] for s in c["blocking_reasons"]})
        for c in decision["nir_candidates"]:
            pair = [observations[uid] for uid in c["uids"]]
            if (len(set(c["units"])) != 2 or any(o["record"] != record or
                    decision["source"] not in o["expert_sources"] or
                    checked[entry, o["uid"]]["source_proposition"]["polarity"] != "present" for o in pair)):
                raise ValueError("invalid source, polarity or record in witness")
            candidates.append(dict(base, 结构候选=c["profile"], 载体=c["carrier"], 指纹=pack(c["uids"]),
                                   卡片带位微米=pack(o["center_um"] for o in pair),
                                   原谱带位微米=pack(o["measured_center_um"] for o in pair),
                                   文献编号=pack(",".join(role) for role in c["role_matches"]),
                                   竞争结构=pack(c["competing_profiles"]), 可能位点=pack(c["site_alternatives"]),
                                   水环境=pack(c["water_environments"]), 限制原因=pack(c["blocking_reasons"])))
    for (entry, record), result in trace.items():
        for o in result["observations"]:
            obs_rows.append({"样本": entry, "声明记录": record, "指纹": o["uid"], "专家来源": pack(o["expert_sources"]),
                             "卡片带位微米": o["center_um"], "原谱带位微米": o.get("measured_center_um"),
                             "状态": o["state"], "带位匹配编号": pack(o["matched_ids"]),
                             "仅供复核编号": pack(o.get("review_only_ids", [])), "位点": pack(o["sites"]),
                             "水环境": pack(o.get("water_environments", [])), "限制原因": pack(o["blocking_reasons"])})
    contexts = [index[k].get("clay_ir_context") or {} for k in checked]
    results = {
        "revision": summary["library_revision"], "reference_sha256": ref_hash, "checked": len(refs),
        "registry_sha256": CIR.load_registry()["_source_sha256"],
        "non_clay_native_fields_changed_vs_previous": dict(sorted(native_diffs.items())),
        "calibration_equal_to_previous": cal == read(before / "calibration_evaluations.json"),
        "groups": len(on["groups"]), "source_records": len(actual),
        "removed_carrier_source_records": removed,
        "group_level_changes_from_previous": len(group_changes),
        "record_level_changes_from_previous": sum(old[k][1]["level"] != row["level"] for k, (_, row) in actual.items()),
        "levels": on["summary"]["overall_level_counts"],
        "independent_consistency_errors": len(verified["issues"]),
        "clay_observations": len(obs_rows), "clay_entry_records": len(trace),
        "clay_entries": len({k[0] for k in trace}),
        "literature_links": sum(len(c.get("candidate_contexts", [])) for c in contexts),
        "not_detected_links_excluded": sum(len(c.get("calculated_not_detected_contexts", [])) for c in contexts),
        "observation_states": dict(Counter(o["状态"] for o in obs_rows)),
        "relation_states": dict(Counter(r["state"] for t in trace.values() for r in t["mir_nir_relations"])),
        "profiles": on["summary"]["clay_profile_count"], "nir_pairs": on["summary"]["clay_nir_pair_count"],
        "masked_nir_pairs": off["summary"]["clay_nir_pair_count"],
        "masked_vs_full_state_changes": decision_changes, "masked_vs_full_record_level_changes": off_level_changes,
        "clay_source_records": len(review), "source_record_states": on["summary"]["clay_record_decisions"],
        "source_records_with_pairs": sum(r["结构候选数"] > 0 for r in review),
        "source_records_with_pairs_by_source": dict(Counter(r["来源"] for r in review if r["结构候选数"])),
        "candidate_rows": len(candidates), "candidate_profiles": dict(Counter(r["结构候选"] for r in candidates)),
        "source_record_blockers": dict(causes.most_common()),
        "mir_nir_witnesses": on["summary"]["clay_independent_MIR_NIR_witnesses"],
        "external_validation": False, "writeback": False,
    }
    out.mkdir(parents=True, exist_ok=False)
    csv_output(out / "observations.csv", obs_rows)
    csv_output(out / "source_records.csv", review)
    csv_output(out / "candidates.csv", candidates)
    (out / "summary.json").write_text(json.dumps(results, ensure_ascii=False, indent=2, sort_keys=True)
                                     + "\n", encoding="utf-8")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--previous", type=Path, default=ROOT / "reports/hunt_clark_r1160/run")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit(args.run_dir, args.previous, args.out), ensure_ascii=False, indent=2))
