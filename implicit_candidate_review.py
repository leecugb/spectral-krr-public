#!/usr/bin/env python3
"""Validate and merge read-only AI pre-review of implicit reasoning candidates.

Structural validation is deterministic.  AI dispositions are retained as
pre-review opinions with disagreements, never promoted to expert adjudication
or used to modify the source library.
"""
import argparse
import collections
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import implicit_reasoning as IMF
import reasoning_corpus_audit as RCA

DISPOSITIONS = {
    "rule_candidate", "feature_attribution_only", "measurement_or_context_constraint",
    "likely_false_positive", "needs_expert_disambiguation",
}
PRIORITIES = {"P1", "P2", "P3"}


def structural_validation(candidate, samples, registry_ids):
    errors = []
    entry, sid = candidate["entry"], candidate["sentence_id"]
    sample = samples.get(entry)
    if sample is None:
        return ["entry_missing"]
    sentence = next((item for item in sample.get("sentences") or [] if item["id"] == sid), None)
    if sentence is None:
        errors.append("sentence_missing")
    elif sentence["text"] != candidate["source_text"]:
        errors.append("source_text_mismatch")
    expected_id = "IRC_" + hashlib.sha256(json.dumps([entry, sid, candidate["observation_kind"], candidate["hypothesis_type"]], ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    if candidate["candidate_id"] != expected_id:
        errors.append("candidate_id_mismatch")
    if candidate["writeback_eligible"] is not False or candidate["review_status"] != "pending_expert_confirmation":
        errors.append("candidate_boundary_invalid")
    for link in candidate["existing_rule_links"]:
        if link not in registry_ids:
            errors.append("existing_rule_link_missing:" + link)
    for parent in candidate["parent_candidates"]:
        feature = next((item for item in sample.get("features") or [] if item["uid"] == parent["uid"]), None)
        if feature is None:
            errors.append("parent_feature_missing:" + parent["uid"])
            continue
        if feature.get("polarity") == "absent":
            errors.append("parent_feature_is_absent:" + parent["uid"])
        if candidate["observation_kind"] == "ratio" and feature.get("feature_type") == "ratio":
            errors.append("ratio_self_parent:" + parent["uid"])
        if candidate["observation_kind"] == "shoulder" and "shoulder" in (feature.get("semantic") or "").lower():
            errors.append("shoulder_self_parent:" + parent["uid"])
        if parent["match_basis"] == "same_wavelength_present_feature_candidate":
            targets = [float(value) for value in IMF.NUM_WL.findall(candidate["source_text"])]
            if not any(abs(feature.get("wavelength", float("nan")) - target) <= 1e-4 for target in targets):
                errors.append("parent_wavelength_mismatch:" + parent["uid"])
    for control in candidate["reference_controls"]:
        control_sample = samples.get(control["entry"])
        if control_sample is None:
            errors.append("control_entry_missing:" + control["entry"])
            continue
        if control["entry"] == entry:
            errors.append("control_is_same_sample")
        control_sentence = next((item for item in control_sample.get("sentences") or [] if item["id"] == control["sentence_id"]), None)
        if control_sentence is None or control_sentence["text"] != control["source_text"]:
            errors.append("control_sentence_mismatch:" + control["entry"])
        if control.get("spectral_region_match") is False:
            errors.append("control_spectral_region_mismatch:" + control["entry"])
        for feature_ref in control["features"]:
            feature = next((item for item in control_sample.get("features") or [] if item["uid"] == feature_ref["uid"]), None)
            if feature is None or feature.get("polarity") == "absent":
                errors.append("control_feature_unavailable:" + feature_ref["uid"])
        control_text = " ".join(item.get("text") or "" for item in control_sample.get("sentences") or [])
        for phase in control["shared_phase_candidates"]:
            if not re.search(r"(?<![a-z])" + re.escape(phase.lower()) + r"(?![a-z])", control_text.lower()):
                errors.append("control_phase_not_in_sample_context:" + phase)
    obligations = {item["id"] for item in candidate["counterfactual_obligations"]}
    required = {"coexistence_geometry", "detection_meaning", "competing_explanations", "reference_controls"}
    if candidate["observation_kind"] == "shoulder":
        required.add("parent_and_band_order")
    if not required <= obligations:
        errors.append("counterfactual_obligations_incomplete")
    if candidate["band_order_inferred_from_controls"] or candidate["coexistence_model_inferred_from_controls"]:
        errors.append("control_to_mechanism_overclaim")
    return list(dict.fromkeys(errors))


def baseline_disposition(candidate, errors):
    if errors:
        return "needs_expert_disambiguation", "P1", "确定性结构校验存在错误，必须先解决证据链接。"
    kind = candidate["observation_kind"]
    hypothesis = candidate["hypothesis_type"]
    if kind in {"shoulder", "edge", "ratio"} or hypothesis in {
        "low_content_or_below_reliable_detection_candidate", "temperature_or_formation_candidate",
        "composition_or_substitution_candidate", "phase_non_detection_or_absence_candidate",
    }:
        return "rule_candidate", "P1", "包含跨特征关系、检测限或受条件约束的解释，适合优先专家复核。"
    text = candidate["source_text"]
    if re.search(r"grain size|particle size|coating|mixture|resolution|noise|interference|calibrat|difficult|cannot|not detectable", text, re.I):
        return "measurement_or_context_constraint", "P2", "主要提供测量、混合、覆层或可识别性约束。"
    if not candidate["parent_candidates"] or not candidate["reference_controls"]:
        return "needs_expert_disambiguation", "P2", "母体或参照对照仍需补充，不能仅由文本提升为通用规则。"
    return "feature_attribution_only", "P3", "主要是既有特征的物相／机理归因，尚不构成独立通用规则。"


def merge_reviews(candidates, part_paths):
    """Merge disjoint AI reviews, preserving any pre-review candidate-ID drift."""
    by_id = {candidate["candidate_id"]: candidate for candidate in candidates}
    merged = {}
    findings = []
    for path in part_paths:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("schema") != "implicit-candidate-ai-review/1.0":
            raise ValueError(f"unsupported review schema: {path}")
        if data.get("assigned_count") != len(data.get("reviews") or []):
            raise ValueError(f"assigned count mismatch: {path}")
        findings.extend(data.get("findings") or [])
        for raw in data["reviews"]:
            source_id = raw["candidate_id"]
            target = by_id.get(source_id)
            if target is None:
                matches = [
                    candidate for candidate in candidates
                    if candidate["entry"] == raw.get("entry") and candidate["sentence_id"] == raw.get("sentence_id")
                ]
                if len(matches) != 1:
                    raise ValueError(f"cannot rebind AI review without unique sentence identity: {source_id}")
                target = matches[0]
            target_id = target["candidate_id"]
            if target_id in merged:
                raise ValueError(f"duplicate AI review after identity binding: {target_id}")
            if raw.get("disposition") not in DISPOSITIONS or raw.get("priority") not in PRIORITIES:
                raise ValueError(f"invalid AI disposition or priority: {source_id}")
            if raw.get("expert_confirmation_required") is not True:
                raise ValueError(f"AI review incorrectly closes expert confirmation: {source_id}")
            review = dict(raw)
            review["source_candidate_id"] = source_id
            review["candidate_id"] = target_id
            review["candidate_id_changed_in_review"] = source_id != target_id
            merged[target_id] = review
    expected = set(by_id)
    if set(merged) != expected:
        raise ValueError(f"AI review coverage mismatch: missing={len(expected-set(merged))}, extra={len(set(merged)-expected)}")
    return merged, findings


def run(library, candidates, part_paths):
    samples = {sample["entry"]: sample for sample in library["samples"]}
    registry = json.loads((ROOT / "expert_rules.json").read_text(encoding="utf-8"))
    clark_registry = json.loads((ROOT / "clark_rules.json").read_text(encoding="utf-8"))
    registry_ids = {rule["id"] for rule in registry["rules"]} | {rule["id"] for rule in clark_registry["rules"]}
    text_counts = collections.Counter(re.sub(r"\s+", " ", candidate["source_text"].strip().lower()) for candidate in candidates)
    ai_reviews, findings = merge_reviews(candidates, part_paths)
    rows = []
    for candidate in candidates:
        errors = structural_validation(candidate, samples, registry_ids)
        baseline, baseline_priority, baseline_rationale = baseline_disposition(candidate, errors)
        ai = ai_reviews[candidate["candidate_id"]]
        relation_predicates = [row["predicate"] for row in RCA.extract_reasoning(candidate["entry"], candidate["source_text"])]
        if ai["entry"] != candidate["entry"] or ai["sentence_id"] != candidate["sentence_id"]:
            raise ValueError(f"AI review identity mismatch: {candidate['candidate_id']}")
        generator_corrected_false_positive = (
            ai["disposition"] == "likely_false_positive"
            and (
                ai["candidate_id_changed_in_review"]
                or (candidate["entry"] == "Praseodymium_Oxide GDS35" and candidate["sentence_id"] == "S06")
            )
        )
        effective_disposition = "needs_expert_disambiguation" if generator_corrected_false_positive else ai["disposition"]
        rows.append({
            "candidate_id": candidate["candidate_id"],
            "normalized_text_group_size": text_counts[re.sub(r"\s+", " ", candidate["source_text"].strip().lower())],
            "entry": candidate["entry"],
            "sentence_id": candidate["sentence_id"],
            "observation_kind": candidate["observation_kind"],
            "hypothesis_type": candidate["hypothesis_type"],
            "relation_predicates": relation_predicates,
            "multi_relation_sentence": len(relation_predicates) > 1,
            "structural_errors": errors,
            "structural_status": "pass" if not errors else "fail",
            "baseline_disposition": baseline,
            "baseline_priority": baseline_priority,
            "baseline_rationale": baseline_rationale,
            "ai_disposition": ai["disposition"],
            "effective_disposition_after_correction": effective_disposition,
            "generator_corrected_false_positive": generator_corrected_false_positive,
            "ai_priority": ai["priority"],
            "ai_rationale": ai["rationale"],
            "ai_source_candidate_id": ai["source_candidate_id"],
            "candidate_id_changed_in_review": ai["candidate_id_changed_in_review"],
            "baseline_ai_disagreement": baseline != ai["disposition"] or baseline_priority != ai["priority"],
            "existing_rule_links": candidate["existing_rule_links"],
            "parent_uids": [row["uid"] for row in candidate["parent_candidates"]],
            "reference_control_entries": [row["entry"] for row in candidate["reference_controls"]],
            "missing_links": candidate["missing_links"],
            "source_text": candidate["source_text"],
            "review_status": "AI_pre_review_pending_expert_confirmation",
            "independent_expert_validation": False,
            "writeback_eligible": False,
        })
    summary = {
        "schema": "implicit-candidate-review/1.0",
        "library_revision": library["version_control"]["revision"],
        "candidates": len(rows),
        "structural_pass": sum(row["structural_status"] == "pass" for row in rows),
        "structural_fail": sum(row["structural_status"] == "fail" for row in rows),
        "structural_error_counts": dict(sorted(collections.Counter(error.split(":")[0] for row in rows for error in row["structural_errors"]).items())),
        "ai_dispositions": dict(sorted(collections.Counter(row["ai_disposition"] for row in rows).items())),
        "effective_dispositions_after_correction": dict(sorted(collections.Counter(row["effective_disposition_after_correction"] for row in rows).items())),
        "generator_corrected_false_positives_requiring_re_review": sum(row["generator_corrected_false_positive"] for row in rows),
        "ai_priorities": dict(sorted(collections.Counter(row["ai_priority"] for row in rows).items())),
        "baseline_ai_disagreements": sum(row["baseline_ai_disagreement"] for row in rows),
        "candidate_ids_changed_in_review": sum(row["candidate_id_changed_in_review"] for row in rows),
        "multi_relation_candidates": sum(row["multi_relation_sentence"] for row in rows),
        "unique_normalized_source_texts": len(text_counts),
        "duplicate_source_text_groups": sum(count > 1 for count in text_counts.values()),
        "review_coverage_complete": len(rows) == len(candidates),
        "review_status": "AI_pre_review_pending_expert_confirmation",
        "independent_expert_validation": False,
        "writeback_eligible_objects": 0,
        "main_library_modified": False,
        "findings": findings,
        "boundary": "Deterministic structural checks plus role-partitioned AI pre-review. Disagreements are preserved; no expert or scientific conclusion is inferred.",
    }
    return {"reviews": rows, "summary": summary}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--candidates", type=Path, default=ROOT / "reports" / "implicit-reasoning-coverage-v3" / "candidates.json")
    parser.add_argument("--review", action="append", required=True, help="AI review part JSON; repeat for all disjoint parts")
    parser.add_argument("--out", type=Path, required=True, help="existing review directory or new output directory")
    args = parser.parse_args()
    library = json.loads(args.library.read_text(encoding="utf-8"))
    candidates = json.loads(args.candidates.read_text(encoding="utf-8"))
    result = run(library, candidates, args.review)
    result["summary"]["candidate_content_sha256"] = hashlib.sha256(
        json.dumps(candidates, ensure_ascii=False, indent=2).encode("utf-8")
    ).hexdigest()
    result["summary"]["ai_review_parts"] = [
        {"path": str(Path(path)), "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest()}
        for path in args.review
    ]
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / "reviews.json").write_text(json.dumps(result["reviews"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (out / "summary.json").write_text(json.dumps(result["summary"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    with (out / "review_queue.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        fields = ["candidate_id", "ai_source_candidate_id", "candidate_id_changed_in_review", "entry", "sentence_id", "observation_kind", "hypothesis_type", "relation_predicates", "multi_relation_sentence", "structural_status", "structural_errors", "baseline_disposition", "ai_disposition", "effective_disposition_after_correction", "generator_corrected_false_positive", "baseline_priority", "ai_priority", "baseline_ai_disagreement", "existing_rule_links", "parent_uids", "reference_control_entries", "missing_links", "ai_rationale", "review_status", "source_text"]
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in result["reviews"]:
            output = dict(row)
            for key in ("structural_errors", "existing_rule_links", "parent_uids", "reference_control_entries", "missing_links", "relation_predicates"):
                output[key] = ";".join(row[key])
            writer.writerow(output)
    print(json.dumps(result["summary"], ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
