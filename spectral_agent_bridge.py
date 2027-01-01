#!/usr/bin/env python3
"""Read-only interoperability layer for Co-Scientist/Robin-style workflows.

The adapter converts the project's frozen evidence into explicit research-plan,
reflection, proximity, review and laboratory-feedback objects. It does not call
an LLM, execute an external agent system, rank mineral identity, or write back
to the main library. Existing report directories are never modified.
"""
import argparse
import collections
import hashlib
import itertools
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
SCHEMA = "spectral-agent-bridge/1.0"
NEGATION = re.compile(
    r"\black(?:ing)?\b|\bno evidence\b|\bnot detectable\b|"
    r"\bdoes not have\b|\babsence\b|\bnot evident\b",
    re.I,
)
NUMERIC_RANGE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:µm|microns?|um|µ)?\s*(?:to|between|–|—)\s*"
    r"\d+(?:\.\d+)?",
    re.I,
)


def _json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _stable_id(*parts):
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def evidence_state(evidence):
    """Return a state that does not confuse unresolved with tested absence."""
    if not evidence:
        return "unresolved_no_record_supports_candidate"
    if evidence.get("filtered_state"):
        return evidence["filtered_state"]
    if evidence.get("ok_count", 0) == 0:
        return "unresolved_no_qualified_record"
    grade = evidence.get("filtered_grade", 0)
    if grade == 0:
        return "not_observed_on_qualified_record"
    if grade == 1:
        return "weak_support_on_qualified_record"
    return "support_on_qualified_record"


def proposition_cautions(text):
    """Flag statement forms that require semantic review, without rewriting them."""
    text = text or ""
    cautions = []
    if re.search(r"\bratio\b", text, re.I) and len(re.findall(r"\d+(?:\.\d+)?", text)) >= 2:
        cautions.append("ratio_statement_must_not_be_reduced_to_single_band")
    if NEGATION.search(text):
        cautions.append("negation_scope_requires_human_review")
    if NUMERIC_RANGE.search(text):
        cautions.append("numeric_interval_requires_separate_proposition")
    return cautions


def _fingerprint_references(feature):
    fingerprint = feature.get("spectral_fingerprint") or {}
    parts = []
    for part in fingerprint.get("parts") or []:
        parts.append({
            "role": part.get("role"),
            "source_uid": part.get("source_uid"),
            "curve": part.get("curve"),
            "sensor": part.get("sensor"),
            "left": part.get("left"),
            "right": part.get("right"),
            "index_start": part.get("index_start"),
            "index_end": part.get("index_end"),
            "point_count": part.get("point_count"),
            "sha256": part.get("sha256"),
        })
    return {
        "status": fingerprint.get("status"),
        "available": feature.get("fingerprint_available"),
        "source_card_sha256": fingerprint.get("source_card_sha256"),
        "parts": parts,
    }


def _feature_reference(feature):
    return {
        "uid": feature.get("uid"),
        "wavelength": feature.get("wavelength"),
        "feature_type": feature.get("feature_type"),
        "status": feature.get("status"),
        "sentence_ids": feature.get("sentence_ids") or [],
        "semantic": feature.get("semantic"),
        "computed_semantic": feature.get("computed_semantic"),
        "source": feature.get("source") or {},
        "fingerprint": _fingerprint_references(feature),
    }


def _matched_features(sample, candidate):
    if not sample:
        return []
    center = candidate.get("center")
    if center is None and candidate.get("proposition_B"):
        center = candidate["proposition_B"].get("candidate_center")
    sid = candidate.get("sentence_id")
    if not isinstance(center, (int, float)):
        return []
    matched = []
    for feature in sample.get("features") or []:
        wavelength = feature.get("wavelength")
        if not isinstance(wavelength, (int, float)) or abs(wavelength - center) > 1e-6:
            continue
        sentence_ids = feature.get("sentence_ids") or []
        if sid and sentence_ids and sid not in sentence_ids:
            continue
        matched.append(_feature_reference(feature))
    return matched


def _candidate_proposition(candidate, sample):
    """Infer a review-only type and polarity from library features and source context."""
    center = candidate.get("center")
    if center is None and candidate.get("proposition_B"):
        center = candidate["proposition_B"].get("candidate_center")
    sid = candidate.get("sentence_id")
    text = candidate.get("source_text") or ""
    features = []
    for feature in (sample or {}).get("features") or []:
        sentence_ids = feature.get("sentence_ids") or []
        if sid and sentence_ids and sid not in sentence_ids:
            continue
        features.append(feature)
    kind = "band_observation"
    basis_uids = []
    if isinstance(center, (int, float)):
        for feature in features:
            interval = feature.get("interval")
            if feature.get("feature_type") != "ratio" or not isinstance(interval, list) or len(interval) != 2:
                continue
            if min(interval) - 1e-6 <= center <= max(interval) + 1e-6:
                kind = "band_depth_ratio"
                basis_uids.append(feature["uid"])
        if kind == "band_observation":
            for feature in features:
                if feature.get("feature_type") == "band" or not isinstance(center, (int, float)):
                    continue
                interval = feature.get("interval")
                wavelength = feature.get("wavelength")
                in_interval = isinstance(interval, list) and len(interval) == 2 and min(interval) - 1e-6 <= center <= max(interval) + 1e-6
                at_center = isinstance(wavelength, (int, float)) and abs(wavelength - center) <= 1e-6
                if in_interval or at_center:
                    kind = "region_observation"
                    basis_uids.append(feature["uid"])
                    break
    if re.search(r"\bmicron\s+region\b", text, re.I) and NEGATION.search(text):
        kind = "region_observation"
    feature_polarities = {
        feature.get("polarity") for feature in features
        if isinstance(center, (int, float)) and feature.get("wavelength") is not None
        and abs(feature["wavelength"] - center) <= 1e-6
    }
    polarity = "absent" if NEGATION.search(text) or "absent" in feature_polarities else "present"
    return {
        "type": kind,
        "polarity": polarity,
        "basis": "same_sentence_library_features_and_source_context",
        "basis_uids": sorted(set(basis_uids)),
        "confirmation_status": "pending_expert_confirmation",
    }


def build_candidate_packet(candidate, sample):
    """Build one evidence object shared by generation, reflection and review."""
    features = _matched_features(sample, candidate)
    evidence = candidate.get("evidence")
    state = evidence_state(evidence)
    cautions = proposition_cautions(candidate.get("source_text"))
    proposition = _candidate_proposition(candidate, sample)
    legacy_point_presence = proposition["type"] == "band_observation" and proposition["polarity"] == "present"
    alternative = candidate.get("label") == "alternative_center"
    fingerprint_parts = sum(
        len(feature["fingerprint"]["parts"]) for feature in features
    )
    reflection = {
        "source_sentence_anchor": "available" if candidate.get("sentence_id") and candidate.get("source_text") else "missing",
        "proposition_fidelity": "review_required" if cautions else "no_targeted_pattern_flag",
        "proposition_cautions": cautions,
        "proposition_type_basis": proposition["basis"],
        "proposition_type_basis_uids": proposition["basis_uids"],
        "proposition_type_confirmation": proposition["confirmation_status"],
        "record_evidence_state": state,
        "alternative_reanchor_required": alternative,
        "alternative_status_basis": "inherited_from_target_anchor" if alternative else "target_anchor",
        "independent_alternative_geometry_evaluated": False if alternative else None,
        "mechanism_attribution": "not_independently_evaluated",
        "matched_feature_count": len(features),
        "fingerprint_part_count": fingerprint_parts,
        "llm_truth_vote_allowed": False,
    }
    return {
        "schema": SCHEMA,
        "candidate_id": candidate["id"],
        "entry": candidate["entry"],
        "sentence_id": candidate.get("sentence_id"),
        "source_text": candidate.get("source_text"),
        "tone": candidate.get("tone"),
        "proposition_B": {
            "type": proposition["type"],
            "polarity": proposition["polarity"],
            "target_center": candidate.get("target"),
            "candidate_center": candidate.get("center"),
            "label": candidate.get("label"),
            "state": state,
            "legacy_state_scope": "single_band_presence_only" if legacy_point_presence else "legacy_evidence_not_type_specific",
            "type_specific_evaluation_state": state if legacy_point_presence else "not_evaluated_by_legacy_bridge",
            "type_specific_evaluation_required": not legacy_point_presence,
        },
        "proposition_H": {
            "source_mechanism_text": candidate.get("mechanism_hypothesis"),
            "state": "not_independently_evaluated",
            "B_does_not_imply_unique_H": True,
        },
        "evidence": evidence,
        "decision": candidate.get("decision"),
        "evidence_rank": candidate.get("evidence_rank"),
        "feature_provenance": features,
        "reflection": reflection,
        "writeback_eligible": False,
    }


def build_proximity_edges(packets):
    """Create comparison edges without semantic merging or preference votes."""
    groups = collections.defaultdict(list)
    for packet in packets:
        key = (
            packet["entry"], packet.get("sentence_id"),
            packet["proposition_B"]["type"], packet["proposition_B"]["polarity"],
        )
        groups[key].append(packet)
    edges = []
    for key in sorted(groups):
        for left, right in itertools.combinations(sorted(groups[key], key=lambda p: p["candidate_id"]), 2):
            labels = {left["proposition_B"]["label"], right["proposition_B"]["label"]}
            relation = "same_sentence_target_alternative" if "alternative_center" in labels else "same_sentence_distinct_target"
            states = {left["proposition_B"]["state"], right["proposition_B"]["state"]}
            edges.append({
                "left_candidate_id": left["candidate_id"],
                "right_candidate_id": right["candidate_id"],
                "entry": key[0],
                "sentence_id": key[1],
                "proposition_type": key[2],
                "polarity": key[3],
                "relation": relation,
                "center_delta_um": round(abs(left["proposition_B"]["candidate_center"] - right["proposition_B"]["candidate_center"]), 6),
                "comparison_mode": "evidence_contrast" if len(states) > 1 else "evidence_priority",
                "semantic_merge_allowed": False,
                "elo_truth_interpretation_allowed": False,
            })
    return edges


def _mica_features(sample):
    features = []
    for feature in (sample or {}).get("features") or []:
        wavelength = feature.get("wavelength")
        if feature.get("feature_type") != "band" or not isinstance(wavelength, (int, float)):
            continue
        if 2.0 < wavelength < 2.5:
            features.append(_feature_reference(feature))
    return features


def _ok_only_window_hits(features):
    positions = [
        feature["wavelength"] for feature in features
        if feature.get("status") == "ok"
    ]
    aloh = any(2.18 < value < 2.24 for value in positions)
    mgoh = any(2.28 < value < 2.42 for value in positions)
    return {"aloh": aloh, "mgoh": mgoh, "both": aloh and mgoh}


def build_work_queue(candidates, actions, samples):
    """Preserve original actions and add explicit adapter review requirements."""
    by_id = {candidate["candidate_id"]: candidate for candidate in candidates}
    queue = []
    for action in actions:
        candidate = by_id.get(action.get("candidate_id"))
        sample = samples.get(action["entry"])
        enriched = dict(action)
        enriched["origin"] = "frozen_reasoning_action"
        if action["type"] == "review_competing_mechanisms":
            features = _mica_features(sample)
            enriched["source_features"] = features
            enriched["source_sentence_ids"] = sorted({
                sid for feature in features for sid in feature["sentence_ids"]
            })
            enriched["ok_only_window_hits"] = _ok_only_window_hits(features)
            enriched["acceptance_criteria"] = [
                "identify_same_curve_and_mineral_phase_for_each_band",
                "report_ok_only_window_sensitivity",
                "obtain_independent_structural_evidence_before_attribution",
            ]
        else:
            enriched["source_features"] = _matched_features(sample, candidate) if candidate else []
            if action.get("reason") == "noise_level":
                enriched["acceptance_criteria"] = [
                    "blinded_expert_band_visibility_review",
                    "retain_unresolved_unless_a_qualified_record_supports_a_decision",
                ]
            else:
                enriched["acceptance_criteria"] = [
                    "reanchor_target_and_alternative_independently",
                    "review_continuum_and_obtain_independent_measurement_if_needed",
                ]
        enriched["writeback_eligible"] = False
        queue.append(enriched)

    for packet in candidates:
        cautions = packet["reflection"]["proposition_cautions"]
        if cautions:
            queue.append({
                "type": "review_proposition_fidelity",
                "candidate_id": packet["candidate_id"],
                "entry": packet["entry"],
                "sentence_id": packet.get("sentence_id"),
                "origin": "adapter_added_semantic_check",
                "reason": cautions,
                "source_features": packet["feature_provenance"],
                "acceptance_criteria": [
                    "human_compare_source_sentence_with_extracted_proposition",
                    "keep_ratio_interval_and_negation_types_distinct",
                ],
                "writeback_eligible": False,
            })
        if packet["reflection"]["alternative_reanchor_required"]:
            queue.append({
                "type": "reanchor_alternative_center",
                "candidate_id": packet["candidate_id"],
                "entry": packet["entry"],
                "sentence_id": packet.get("sentence_id"),
                "target": packet["proposition_B"]["candidate_center"],
                "origin": "adapter_added_geometry_check",
                "reason": "alternative_status_was_inherited_from_target_anchor",
                "source_features": packet["feature_provenance"],
                "acceptance_criteria": [
                    "recompute_geometry_around_alternative_center",
                    "do_not_reuse_target_anchored_position_status",
                ],
                "writeback_eligible": False,
            })
    return queue


def build_feedback_requests(queue):
    """Create Robin-style lab/expert feedback requests, not completed feedback."""
    requests = []
    for item in queue:
        kind = item["type"]
        if kind == "review_competing_mechanisms":
            channel = "same_curve_phase_check_and_independent_structural_evidence"
        elif kind == "review_proposition_fidelity":
            channel = "independent_proposition_adjudication"
        elif kind == "reanchor_alternative_center" or item.get("reason") == "position_mismatch_review":
            channel = "deterministic_reanalysis_then_expert_or_independent_measurement"
        elif item.get("reason") == "noise_level":
            channel = "blinded_band_visibility_review_and_optional_higher_quality_record"
        else:
            channel = "independent_expert_review"
        requests.append({
            "feedback_request_id": _stable_id(kind, item.get("candidate_id"), channel),
            "candidate_id": item.get("candidate_id"),
            "entry": item["entry"],
            "request_type": kind,
            "channel": channel,
            "acceptance_criteria": item["acceptance_criteria"],
            "status": "requested_not_completed",
            "independent_evidence_received": False,
            "writeback_eligible": False,
        })
    return requests


def _meta_directives(packets, queue):
    states = collections.Counter(packet["proposition_B"]["state"] for packet in packets)
    cautions = collections.Counter(
        caution for packet in packets
        for caution in packet["reflection"]["proposition_cautions"]
    )
    directives = []
    for caution, count in sorted(cautions.items()):
        directives.append({
            "pattern": caution,
            "count": count,
            "next_action": "human_proposition_audit_before_headline_recomputation",
            "automatic_writeback": False,
        })
    if states.get("unresolved_no_qualified_record"):
        directives.append({
            "pattern": "zero_qualified_records_is_not_a_qualified_negative",
            "count": states["unresolved_no_qualified_record"],
            "next_action": "report_unresolved_separately_and_request_targeted_review",
            "automatic_writeback": False,
        })
    for kind in ("reanchor_alternative_center", "review_competing_mechanisms"):
        count = sum(item["type"] == kind for item in queue)
        if count:
            directives.append({
                "pattern": kind,
                "count": count,
                "next_action": "complete_evidence_check_before_any_new_library_version",
                "automatic_writeback": False,
            })
    return directives


def build_bridge(results, candidates, actions, library, summary):
    """Build the complete adapter model in memory without writing any files."""
    del results  # The candidate packets already contain the evaluated evidence.
    samples = {sample["entry"]: sample for sample in library["samples"]}
    packets = [build_candidate_packet(candidate, samples.get(candidate["entry"])) for candidate in candidates]
    edges = build_proximity_edges(packets)
    queue = build_work_queue(packets, actions, samples)
    feedback = build_feedback_requests(queue)
    directives = _meta_directives(packets, queue)
    states = collections.Counter(packet["proposition_B"]["state"] for packet in packets)
    proposition_types = collections.Counter(packet["proposition_B"]["type"] for packet in packets)
    polarities = collections.Counter(packet["proposition_B"]["polarity"] for packet in packets)
    caution_counts = collections.Counter(
        caution for packet in packets
        for caution in packet["reflection"]["proposition_cautions"]
    )
    research_plan = {
        "schema": SCHEMA,
        "goal": "test_band_observation_B_before_mechanism_attribution_H",
        "library_revision": summary.get("library_revision"),
        "input_sha256": summary.get("input_sha256", {}),
        "constraints": [
            "official_records_and_fingerprints_are_evidence_not_llm_preferences",
            "unresolved_is_distinct_from_qualified_negative",
            "alternative_centers_require_independent_reanchor",
            "mechanism_attribution_requires_independent_evidence",
            "all_generated_or_evolved_objects_require_human_adjudication",
            "automatic_writeback_is_forbidden",
        ],
        "coverage": {
            "candidates": len(packets),
            "original_review_actions": len(actions),
            "adapter_review_work_items": len(queue),
        },
    }
    role_views = {
        "co_scientist": {
            "supervisor": {"research_plan": "research_plan.json", "work_queue": "review_work_queue.json"},
            "context_memory": {"input_sha256": research_plan["input_sha256"], "restart_requires_same_snapshot": True},
            "generation": {"candidate_packets": "candidate_packets.json", "novel_mechanism_generation_executed": False},
            "reflection": {"reviews": "reflection.json", "deterministic_checks_first": True},
            "ranking": {"elo_executed": False, "elo_is_not_scientific_truth": True, "existing_evidence_rank_retained": True},
            "proximity": {"edges": "proximity_edges.json", "semantic_merge_allowed": False},
            "evolution": {"new_candidates_must_reenter_reflection": True, "overwrite_existing_candidates": False},
            "meta_review": {"directives": directives, "prompt_fine_tuning_or_backpropagation_executed": False},
        },
        "robin": {
            "crow": {
                "role": "propose_measurement_and_validation_strategy_only",
                "tasks": sorted({item["type"] for item in queue}),
                "literature_search_executed": False,
            },
            "falcon": {
                "role": "deep_candidate_briefs_with_counterevidence",
                "candidate_packets": "candidate_packets.json",
                "external_literature_verification_executed": False,
            },
            "finch": {
                "role": "deterministic_spectral_analysis_not_llm_geometry",
                "jobs": [
                    {"candidate_id": item.get("candidate_id"), "operation": item["type"], "status": "pending"}
                    for item in queue if item["type"] in {"reanchor_alternative_center", "review_competing_mechanisms"}
                ],
                "deterministic_CR_repetition_adds_independence": False,
                "parameter_sensitivity_trajectories_allowed": True,
            },
            "lab_in_the_loop": {
                "feedback_requests": "lab_feedback_requests.json",
                "completed_feedback_count": 0,
                "ingestion_contract": {
                    "required_fields": [
                        "feedback_id", "candidate_id", "actor_role", "observed_at",
                        "independence", "source_library_revision", "source_sha256", "before_evidence_sha256",
                        "payload_sha256", "human_adjudication",
                    ],
                    "append_only": True,
                    "writeback_eligible": False,
                    "multiple_agent_repetition_is_not_independent_measurement": True,
                },
            },
        },
    }
    adapter_summary = {
        "schema": SCHEMA,
        "library_revision": summary.get("library_revision"),
        "candidate_count": len(packets),
        "target_candidates": sum(packet["proposition_B"]["label"] == "target_center" for packet in packets),
        "alternative_candidates": sum(packet["proposition_B"]["label"] == "alternative_center" for packet in packets),
        "evidence_states": dict(sorted(states.items())),
        "proposition_types": dict(sorted(proposition_types.items())),
        "polarities": dict(sorted(polarities.items())),
        "proposition_type_confirmation": "pending_expert_confirmation",
        "legacy_type_evaluation_required": sum(packet["proposition_B"]["type_specific_evaluation_required"] for packet in packets),
        "proposition_cautions": dict(sorted(caution_counts.items())),
        "proximity_edges": len(edges),
        "original_review_actions": len(actions),
        "adapter_review_work_items": len(queue),
        "adapter_added_work_items": len(queue) - len(actions),
        "feedback_requests": len(feedback),
        "completed_feedback": 0,
        "writeback_eligible_objects": 0,
        "external_agent_system_executed": False,
        "attribution_accuracy_established": False,
        "boundary": "Interoperability objects only. No external agent, independent expert, new measurement, or library writeback was executed.",
    }
    return {
        "research_plan": research_plan,
        "candidate_packets": packets,
        "reflection": [
            {"candidate_id": packet["candidate_id"], **packet["reflection"]}
            for packet in packets
        ],
        "proximity_edges": edges,
        "review_work_queue": queue,
        "role_views": role_views,
        "lab_feedback_requests": feedback,
        "summary": adapter_summary,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir", type=Path, required=True)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    report = args.report_dir.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    bridge = build_bridge(
        _json(report / "checks.json"),
        _json(report / "candidates.json"),
        _json(report / "evolution_actions.json"),
        _json(args.library),
        _json(report / "summary.json"),
    )
    for name, value in bridge.items():
        (out / f"{name}.json").write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    manifest = {
        "schema": SCHEMA,
        "source_report_dir": str(report),
        "files": sorted(f"{name}.json" for name in bridge),
        "input_directory_modified": False,
        "main_library_modified": False,
    }
    (out / "agent_bridge.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(bridge["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
