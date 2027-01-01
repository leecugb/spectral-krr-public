#!/usr/bin/env python3
"""Candidate generation, proximity, evidence ranking, evolution and meta-review.

This module implements a conservative Co-Scientist/Robin-style loop for the
project. It never decides mineral identity and never writes to the main library.
All outputs are review candidates or review actions, not adjudications.
"""
import collections
import hashlib
import json

import spectral_inference as SI

SCHEMA = "spectral-reasoning-candidates/1.0"


def _id(entry, sid, target, kind, center):
    raw = json.dumps([entry, sid, target, kind, center], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def proximity_key(candidate):
    """Deduplicate only exact evidence objects, not merely similar wording."""
    return (
        candidate["entry"], candidate["sentence_id"], candidate["proposition"],
        candidate["label"], candidate["center"],
    )


def generate_candidates(results):
    """Generate target and alternative band hypotheses from replay checks."""
    candidates = []
    for entry, value in results.items():
        for check in value["checks"]:
            if "curves" not in check:
                continue
            sid = check["sentence"]
            target = float(check["wavelength"])
            category, tone, text = value["sentences"][sid]
            base = {
                "entry": entry,
                "sentence_id": sid,
                "target": target,
                "category": category,
                "tone": tone,
                "source_text": text,
                "proposition": "band_observation",
                "mechanism_hypothesis": text,
                "writeback_eligible": False,
            }
            candidates.append(dict(base, id=_id(entry, sid, target, "target", target), label="target_center", center=target))
            # Alternative observed centres are hypotheses, not automatic replacements.
            for center in sorted({round(record["band_pos"], 4) for record in check["curves"] if abs(record["band_pos"] - target) > 0.02}):
                candidates.append(dict(base, id=_id(entry, sid, target, "alternative", center), label="alternative_center", center=center))
    unique = {}
    for candidate in candidates:
        unique.setdefault(proximity_key(candidate), candidate)
    return list(unique.values())


def evaluate_candidate(candidate, results):
    """Apply record-quality gates before any candidate comparison."""
    check = next(
        check for check in results[candidate["entry"]]["checks"]
        if check.get("sentence") == candidate["sentence_id"]
        and check.get("wavelength") == candidate["target"]
        and "curves" in check
    )
    curves = check["curves"]
    if candidate["label"] == "alternative_center":
        curves = [record for record in curves if abs(record["band_pos"] - candidate["center"]) <= 0.02]
    if not curves:
        return dict(candidate, evidence=None, decision="unresolved", reason="no_record_supports_alternative_center")
    summary = SI.summarize_curve_evidence(curves)
    if summary["filtered_grade"] >= 2:
        decision = "supported"
    elif summary["filtered_grade"] == 1:
        decision = "weak_support"
    elif summary["raw_grade"] > 0:
        decision = "downgraded_to_unresolved"
    else:
        decision = "unresolved"
    return dict(candidate, evidence=summary, decision=decision, reason=summary["dominant_status"])


def rank_candidates(results):
    """Rank evidence quality, never mineral-attribution probability."""
    evaluated = [evaluate_candidate(candidate, results) for candidate in generate_candidates(results)]
    evaluated.sort(key=lambda candidate: (
        -(candidate["evidence"]["filtered_grade"] if candidate["evidence"] else 0),
        -(candidate["evidence"]["all_curves_grade"] if candidate["evidence"] else 0),
        -(candidate["evidence"]["ok_count"] if candidate["evidence"] else 0),
        candidate["entry"], candidate["sentence_id"], candidate["label"], candidate["center"],
    ))
    for index, candidate in enumerate(evaluated, 1):
        candidate["evidence_rank"] = index
    return evaluated


def evolution_actions(ranked, results):
    """Generate review actions and new-version suggestions without overwriting."""
    actions = []
    for candidate in ranked:
        if candidate["decision"] != "downgraded_to_unresolved":
            continue
        if candidate["label"] == "alternative_center":
            # Alternatives that fail their own record gate are logged but do not
            # generate another speculative endpoint.
            continue
        status = candidate["reason"]
        if status == "position_mismatch_review":
            action = "review_continuum_or_request_independent_measurement"
        elif status == "noise_level":
            action = "retain_unresolved_and_request_higher_quality_record"
        else:
            action = "expert_review_evidence_conditions"
        actions.append({
            "type": action,
            "candidate_id": candidate["id"],
            "entry": candidate["entry"],
            "sentence_id": candidate["sentence_id"],
            "target": candidate["target"],
            "new_version_of": candidate["id"],
            "reason": status,
            "requires": "human_adjudication",
            "writeback_eligible": False,
        })
    for entry, value in results.items():
        for check in value["checks"]:
            if "inferred_structure" not in check:
                continue
            hits = SI.mica_window_hits(check["band_positions_2.0_2.5"])
            if hits["both"]:
                actions.append({
                    "type": "review_competing_mechanisms",
                    "candidate_id": _id(entry, check.get("sentence", "mica_structure"), "dual_window", "dual_window", None),
                    "entry": entry,
                    "sentence_id": check.get("sentence"),
                    "target": None,
                    "new_version_of": None,
                    "reason": "AlOH_and_MgOH_windows_both_hit",
                    "candidates": hits["candidates"],
                    "requires": "human_adjudication_and_independent_structural_evidence",
                    "writeback_eligible": False,
                })
    return actions


def meta_review(ranked, actions, results):
    """Summarize recurring evidence failures without turning them into facts."""
    transitions = collections.Counter()
    for candidate in ranked:
        evidence = candidate["evidence"]
        if evidence:
            transitions[(evidence["raw_grade"], evidence["filtered_grade"])] += 1
    action_types = collections.Counter(action["type"] for action in actions)
    return {
        "schema": SCHEMA,
        "candidate_count": len(ranked),
        "raw_filtered_transitions": {f"{raw}->{filtered}": count for (raw, filtered), count in sorted(transitions.items())},
        "action_counts": dict(action_types),
        "review_patterns": [
            {"pattern": "ungated_max_depth_may_use_noise_or_displaced_records", "action": "apply_record_quality_gate_before_ranking"},
            {"pattern": "fixed_rule_priority_can_hide_competing_mechanisms", "action": "preserve_all_window_hits_and_unresolved_state"},
            {"pattern": "evolution_must_not_rewrite_history", "action": "create_review_only_new_versions_with_human_confirmation"},
        ],
        "automatic_writeback": False,
        "attribution_accuracy_established": False,
    }


def run(results):
    ranked = rank_candidates(results)
    actions = evolution_actions(ranked, results)
    return {
        "candidates": ranked,
        "evolution_actions": actions,
        "meta_review": meta_review(ranked, actions, results),
    }
