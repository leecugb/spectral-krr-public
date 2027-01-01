#!/usr/bin/env python3
"""Audit the Hunt/Clark framework against a checked-pair baseline and a full run."""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hunt_rules as HR
from card_audit.audit_synergy_consistency import audit as check_synergy


def read(path):
    return json.loads(path.read_bytes())


def identity(row):
    item = row.get("identity", row)
    return item["entry"], item["uid"]


def unique(rows, key=identity):
    result = {key(r): r for r in rows}
    if len(rows) != len(result):
        raise ValueError("duplicate audit identity")
    return result


def table(path, rows, header=None):
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=header or list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def pack(values):
    return " | ".join(sorted(set(values)))


def audit(run, baseline, out):
    payload = read(baseline / "checked_pairs.json")
    checked = unique(payload["pairs"])
    refs = unique(read(run / "calibration_references.json"))
    cal = unique(read(run / "calibration_evaluations.json"))
    native = unique(read(run / "native_evaluations.json"))
    library = read(ROOT / "sample_parse_library.json")
    run_info = read(run / "summary.json")
    ref_hash = sha256(json.dumps(list(refs.values()), ensure_ascii=False, sort_keys=True,
                                 separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
    if not (run_info["library_revision"] == library["version_control"]["revision"] == payload["library_revision"]
            and run_info["expert_calibration_baseline_sha256"] == payload["reference_sha256"] == ref_hash
            and run_info["official_full_record_reasoning"] and not run_info["native_feature_errors"]
            and set(refs) == set(checked) == set(cal) and set(checked) <= set(native)):
        raise ValueError("baseline or run scope mismatch")
    groups = read(run / "synergy_groups.json")
    summary = read(run / "synergy_summary.json")
    scoped = summary["schema"] == "expert-valid-genetic-synergy/1.3"
    clay = read(run / "synergy_clay_records.json") if scoped or summary["schema"] == "expert-valid-genetic-synergy/1.2" else None
    independent = check_synergy(library, list(refs.values()), list(cal.values()), list(native.values()), groups, summary, clay)
    if independent["issues"]:
        raise ValueError(independent["issues"][:3])
    def group_key(group):
        return group["entry"], group["source_id"]
    before = unique(read(baseline / "synergy_groups.json"), group_key)
    after = unique(groups, group_key)
    removed = sorted(set(before) - set(after))
    if set(after) - set(before) or (removed and (not scoped or any(k[1] != "attribution:fe_related" for k in removed))):
        raise ValueError("unexpected group membership scope change")
    no_source = {(r["entry"], r["uid"]) for r in summary.get("attribution_scope_restrictions", [])
                 if r["attribution_scope"]["kind"] == "explicitly_unassigned"} if scoped else set()
    changed_members = 0
    baseline_cal = unique(read(baseline / "calibration_evaluations.json"))
    if set(baseline_cal) != set(checked) or summary["schema"] not in {"expert-valid-genetic-synergy/1.1", "expert-valid-genetic-synergy/1.2", "expert-valid-genetic-synergy/1.3"}:
        raise ValueError("incompatible reference scope or synergy schema")

    def record_members(group):
        return unique(group["records"], key=lambda r: r["record"])

    changes, source_links = [], []
    memberships = defaultdict(set)
    for key, group in after.items():
        prior = before[key]
        previous, current = record_members(prior), record_members(group)
        if set(previous) != set(current):
            raise ValueError(f"record scope changed: {key}")
        for name, record in current.items():
            if sorted(previous[name]["member_uids"]) != sorted(record["member_uids"]):
                expected = [u for u in previous[name]["member_uids"] if (key[0], u) not in no_source]
                if sorted(expected) != sorted(record["member_uids"]):
                    raise ValueError(f"unexpected group members changed: {key}, {name}")
                changed_members += 1
            for uid in record["member_uids"]:
                memberships[group["entry"], uid].add(group["source_id"])
            for link in record["hunt_source_compatibility_rows"]:
                uid = link["uid"]
                if link["record"] != name or uid not in record["member_uids"]:
                    raise ValueError(f"mechanism source scope error: {key}, {name}, {uid}")
                source_links.append({
                    "卡号": checked[group["entry"], uid]["card"][:3], "样本": group["entry"], "UID": uid,
                    "声明记录": name, "归属组": group["source_id"], "记录等级": record["level"],
                    "Hunt规则": link["rule_id"], "载体映射相容": link["compatible"],
                    "Clark必需检查": pack(link["required_clark_rules"]),
                    "联合条件满足": link["joint_constraints_satisfied"], "未满足条件": pack(link["blocking_reasons"]),
                })
        old, new = [g["overall_genetic_confidence"]["level"] for g in (prior, group)]
        if old == new:
            continue
        entry, source = key
        record = prior["selected_record"]
        past, now = [next(r for r in g["records"] if r["record"] == record) for g in (prior, group)]
        links = now["hunt_source_compatibility_rows"]
        changes.append({"卡号": checked[entry, past["member_uids"][0]]["card"][:3], "样本": entry, "归属组": source,
                        "原等级": old, "现等级": new, "原Hunt": pack(past["hunt_supported_rule_ids"]),
                        "原Clark": pack(past["clark_physical_satisfied_rule_ids"]),
                        "触发UID": pack(link["uid"] for link in links),
                        "未满足条件": pack(reason for link in links for reason in link["blocking_reasons"]),
                        "原选记录": record})
    hunt = HR.load_registry()
    clark = read(ROOT / "clark_rules.json")
    clark_index = unique(clark["rules"], key=lambda rule: rule["id"])
    hc, cc = defaultdict(list), defaultdict(list)
    requirements = Counter()
    support, supported_keys, geometric, signed = set(), set(), set(), Counter()
    trace = []
    for key, pair in checked.items():
        entry, uid = key
        ref, result = refs[key], native[key]
        name = ref["source_record"]["record"]
        if (pair["checked"] is not True or ref["fingerprint_available_checkbox_checked"] is not True
                or ref["source_proposition"] != pair["source_proposition"]
                or ref["source_proposition"]["expert_text_immutable"] != pair["expert_semantic"]
                or pair["source_record"]["record"] != name
                or result["hunt_context"]["registry_sha256"] != hunt["_registry_sha256"]):
            raise ValueError(f"stale reference or rules: {key}")
        candidates = result["hunt_context"]["candidates"]
        guards = result["clark_context"]["guards"]
        for item in guards:
            definition = clark_index[item["rule_id"]]
            if any(item[field] != definition[field] for field in ("source", "forbidden_inference")):
                raise ValueError(f"Clark definition mismatch: {key}, {item['rule_id']}")
            cc[item["rule_id"]].append(item)
        for item in candidates:
            rid = item["rule_id"]
            hc[rid].append(item)
            if item["state"] == "evidence_missing_measurement_preconditions":
                missing = set(item["measurement_scope"].get("missing_evidence", []))
                categories = set()
                for field in missing:
                    categories.add("white_reference" if "white_standard" in field else field)
                requirements[pack(categories) or "other"] += 1
            for r in item["geometry_compatible_records"]:
                geometric.add((entry, rid, r))
            for r in item["compatible_records"]:
                if (r != name or item["state"] not in {"candidate_supported_not_confirmed", "weak_candidate_supported_not_confirmed"}
                        or result["polarity"] != "present"):
                    raise ValueError(f"support scope error: {key}")
                support.add((entry, rid, r))
                supported_keys.add(key)
                signed[result["evaluation"]["state"]] += 1
        trace.append({"卡号": pair["card"][:3], "样本": entry, "UID": uid, "极性": result["polarity"],
                      "专家语义": pair["expert_semantic"], "声明记录": name, "类型化求值": result["execution_type"],
                      "声明记录观测": cal[key]["declared_record_state"],
                      "Clark直接约束": result["clark_context"]["guard_state"],
                      "Clark范围状态": result["clark_context"]["scope_guard_state"],
                      "Clark待补": pack(g["rule_id"] for g in guards if g["status"] in {"evidence_missing","violated"}),
                      "Hunt候选": pack(c["rule_id"]+"="+c["state"] for c in candidates),
                      "Hunt同记录支持": pack(c["rule_id"] for c in candidates if name in c["compatible_records"]),
                      "专家归属组": pack(memberships[key]), "H状态": result["H_state"]})
    hrows, crows = [], []
    for rule in hunt["rules"]:
        rid = rule["id"]
        rows = hc[rid]
        counts = Counter(x["state"] for x in rows)
        hrows.append({"Hunt规则": rid, "载体": rule["carrier"], "机制": rule["process"], "位点": rule.get("site"),
                      "项目触发位置µm": " | ".join(map(str,rule["trigger"]["wavelengths"])),
                      "触发行": len(rows), "测量前提缺失": counts["evidence_missing_measurement_preconditions"],
                      "几何相容去重数": sum(r==rid for _,r,_ in geometric),
                      "候选支持行": sum(bool(x["compatible_records"]) for x in rows),
                      "支持去重数": sum(r==rid for _,r,_ in support),
                      "状态分布": json.dumps(counts,sort_keys=True),
                      "竞争解释": pack(rule.get("competing_explanations",[])), "禁止推断": rule["forbidden_inference"],
                      "项目登记出处": rule["source"]})
    for rule in clark["rules"]:
        rows = cc[rule["id"]]
        counts = Counter(x["status"] for x in rows)
        crows.append({"Clark检查": rule["id"], "含义": rule["title"], "触发行": len(rows),
                      "满足": counts["satisfied"], "缺证": counts["evidence_missing"],
                      "不适用": counts["not_applicable"], "违反": counts["violated"],
                      "直接绑定": sum(g["state_binding"] for g in rows),
                      "所需证据": pack(rule["required_evidence"]), "项目登记出处": rule["source"]})
    result = dict(revision=payload["library_revision"], reference_hash=ref_hash, checked=len(checked),
                  attached_features=sum(bool(row["Hunt候选"]) for row in trace),
                  hunt_candidates=sum(map(len,hc.values())), hunt_states=dict(Counter(x["state"] for rows in hc.values() for x in rows)),
                  missing_prerequisite_sets=dict(requirements), geometry_unique=len(geometric),
                  supported_unique=len(support), supported_features=len(supported_keys), support_by_trigger_state=dict(signed),
                  supported_by_rule=dict(Counter(rid for _,rid,_ in support)),
                  clark_checks=sum(map(len,cc.values())), clark_counts=dict(Counter(x["status"] for rows in cc.values() for x in rows)),
                  clark_scope_states=dict(Counter(row["Clark范围状态"] for row in trace)),
                  declared_observation_changes=sum(cal[k]["declared_record_state"] != r["declared_record_state"]
                                                   for k, r in baseline_cal.items()),
                  group_record_members_unchanged=not removed and not changed_members, source_links=len(source_links),
                  carrier_compatible_links=sum(row["载体映射相容"] for row in source_links),
                  joint_links=sum(row["联合条件满足"] for row in source_links),
                  H_states=dict(Counter(row["H状态"] for row in trace)),
                  previous_levels=dict(Counter(x["overall_genetic_confidence"]["level"] for x in before.values())),
                  levels=summary["overall_level_counts"], changed_groups=len(changes),
                  independent_synergy_audit=independent["summary"], external_validation=False, writeback=False)
    if scoped:
        result.update(removed_carrier_groups=removed, changed_record_memberships=changed_members)
    out.mkdir(parents=True,exist_ok=False)
    table(out/"hunt.csv",hrows)
    table(out/"clark.csv",crows)
    table(out/"trace.csv",trace)
    if source_links:
        table(out/"source_links.csv", source_links)
    if changes:
        table(out/"changes.csv",changes)
    (out/"summary.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, default=ROOT / "reports/checked_geometry_r1160")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit(args.run_dir, args.baseline, args.out), ensure_ascii=False, indent=2))
