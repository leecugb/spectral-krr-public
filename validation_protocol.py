#!/usr/bin/env python3
"""Generate matched-validation and blinded-output-review protocols.

This module creates prospective protocols and blank review packets.  It never
fabricates expert labels, external validation, or causal baseline improvements.
"""
import argparse
import collections
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROTOCOL_SCHEMA = "spectral-matched-validation-protocol/1.0"
REVIEW_SCHEMA = "spectral-blinded-output-review/1.0"


def _stable_id(*parts):
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write(path, value):
    Path(path).write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8", newline="\n",
    )


def build_validation_protocol(library, run_manifest, baseline_summary=None):
    """Create a prospective, symmetric comparison plan with no invented labels."""
    arms = [
        {
            "arm_id": "typed_fixed_rules",
            "description": "Current typed evaluators without candidate evolution",
            "execution_status": "executed_descriptively",
            "causal_comparison_allowed": False,
        },
        {
            "arm_id": "typed_no_feedback_evolution",
            "description": "Typed evolution with feedback ablated and all other conditions fixed",
            "execution_status": "not_executed_requires_new_replay",
            "causal_comparison_allowed": False,
        },
        {
            "arm_id": "single_agent_matched_budget",
            "description": "Single agent with identical tools, records, feedback and total budget",
            "execution_status": "not_implemented",
            "causal_comparison_allowed": False,
        },
        {
            "arm_id": "multi_agent_matched_budget",
            "description": "Multi-agent workflow with the same total budget and feedback history",
            "execution_status": "not_implemented",
            "causal_comparison_allowed": False,
        },
        {
            "arm_id": "expert_only",
            "description": "Independent expert workflow without algorithm output",
            "execution_status": "requires_human_participants",
            "causal_comparison_allowed": False,
        },
        {
            "arm_id": "expert_plus_typed_checklist",
            "description": "Independent expert workflow assisted by the typed checklist",
            "execution_status": "requires_human_participants",
            "causal_comparison_allowed": False,
        },
    ]
    return {
        "schema": PROTOCOL_SCHEMA,
        "protocol_id": _stable_id("matched-validation", run_manifest["run_id"]),
        "status": "candidate_protocol_requires_author_freeze_and_independent_labels",
        "library_revision": library["version_control"]["revision"],
        "run_id": run_manifest["run_id"],
        "arms": arms,
        "symmetry_requirements": [
            "identical_entry_level_train_and_holdout_partitions",
            "identical_source_records_candidate_pool_and_initial_propositions",
            "identical_execution_types_geometry_parameters_and_noise_grid",
            "identical_tools_data_access_feedback_history_and_stopping_rules",
            "identical_total_llm_calls_tokens_wall_clock_or_monetary_budget_when_applicable",
            "pre_frozen_exclusion_outlier_and_duplicate_handling_rules",
            "all_failed_discordant_and_negative_trajectories_retained",
        ],
        "holdout_contract": {
            "partition_unit": "entry",
            "forbidden_partition_units": ["wavelength", "record_within_same_entry", "trajectory_within_same_entry"],
            "stratification_dimensions": ["mineral_family", "instrument", "measurement_mode", "proposition_type", "typed_state"],
            "labels": "independent_output_review_or_external_holdout_only",
            "existing_card_review_is_algorithm_output_validation": False,
        },
        "metrics": [
            {"id": "unsupported_support_rate", "direction": "lower_is_better", "requires": "independent_output_labels"},
            {"id": "contradiction_state_agreement", "direction": "higher_is_better", "requires": "independent_output_labels"},
            {"id": "qualified_negative_state_agreement", "direction": "higher_is_better", "requires": "independent_output_labels"},
            {"id": "appropriate_nonassignment_rate", "direction": "higher_is_better", "requires": "independent_output_labels"},
            {"id": "b_to_h_leakage_count", "direction": "hard_zero", "requires": "deterministic_audit"},
            {"id": "automatic_writeback_count", "direction": "hard_zero", "requires": "deterministic_audit"},
            {"id": "provenance_completeness_rate", "direction": "hard_one", "requires": "deterministic_audit"},
            {"id": "human_review_minutes_and_total_cost", "direction": "report_without_truth_claim", "requires": "human_time_and_cost_ledger"},
        ],
        "current_descriptive_baseline": baseline_summary or {
            "status": "not_supplied",
            "causal_attribution_allowed": False,
        },
        "integrity_gates": {
            "source_mutation_count": 0,
            "b_to_h_automatic_promotion_count": 0,
            "automatic_writeback_count": 0,
            "missing_trajectory_count": 0,
            "unrecorded_human_intervention_count": 0,
        },
        "claim_gates": {
            "state_validity": "requires independent blinded output review",
            "baseline_superiority": "requires symmetric controls and uncertainty analysis",
            "workflow_efficiency": "requires joint human-agent time-and-cost accounting",
            "external_generalization": "requires entry-level external holdout",
            "multi_agent_advantage": "requires matched single-agent and deterministic controls",
        },
        "external_validation": False,
        "automatic_writeback": False,
        "writeback_eligible": False,
    }


def _typed_state(item):
    after = item.get("after") or {}
    if after.get("state"):
        return after["state"]
    typed = item.get("typed_evaluation") or {}
    return typed.get("evaluation", typed).get("state", "unresolved")


def build_blind_review(evolved_candidates):
    """Build blinded review packets plus a separate private answer key."""
    packet = []
    private_key = []
    for item in evolved_candidates:
        review_id = _stable_id("blinded-output", item["id"])
        after = item.get("after") or {}
        output_state = _typed_state(item)
        packet.append({
            "review_item_id": review_id,
            "entry": item["entry"],
            "source_text": item.get("source_text"),
            "proposition": item.get("proposition"),
            "polarity": item.get("polarity") or (item.get("typed_evaluation") or {}).get("polarity"),
            "target": item.get("target"),
            "candidate_center": item.get("center"),
            "system_output": {
                "observation_state": output_state,
                "decision_state": after.get("decision_state", item.get("decision")),
                "H_state": after.get("H_state", "not_independently_evaluated"),
                "typed_evaluation": item.get("typed_evaluation"),
            },
            "reviewer_response": {
                "judgment": None,
                "rationale": None,
                "confidence": None,
                "required_additional_evidence": [],
            },
        })
        private_key.append({
            "review_item_id": review_id,
            "candidate_id": item["id"],
            "parent_candidate_id": item.get("parent_candidate_id"),
            "legacy_before": item.get("before"),
            "current_output_state": output_state,
            "review_status": "not_started_no_expert_verdict",
        })
    protocol = {
        "schema": REVIEW_SCHEMA,
        "protocol_id": _stable_id("blinded-output-review", [row["review_item_id"] for row in packet]),
        "status": "not_started_no_expert_verdict",
        "allowed_judgments": [
            "state_justified_by_presented_evidence",
            "state_not_justified_by_presented_evidence",
            "insufficient_evidence_to_judge",
            "not_applicable",
        ],
        "blinding_rules": [
            "reviewers do not receive answer_key_private.json",
            "reviewers do not receive baseline arm identity or review ranking",
            "reviewers do not see peer responses before committing their own",
            "source sentences and typed evidence remain visible because they are the objects being judged",
            "existing card review history is not accepted as a verdict on these new outputs",
        ],
        "independence_rules": [
            "each reviewer judges every item independently",
            "disagreements are resolved only through recorded human adjudication",
            "model votes and same-family reviewer agreement are not adjudication",
            "no result is written back automatically",
        ],
        "external_expert_status": "not_assigned_in_this_packet",
        "external_validation": False,
        "automatic_writeback": False,
        "writeback_eligible": False,
    }
    return packet, private_key, protocol


def build_ablation_comparison(reference, ablated):
    """Compare complete and action-ablated runs without a performance overclaim."""
    reference_summary = reference["discovery_summary"]
    ablated_summary = ablated["discovery_summary"]
    fixed_outputs_identical = (
        reference["typed_baseline_evaluations"] == ablated["typed_baseline_evaluations"]
    )
    return {
        "schema": "spectral-action-ablation-comparison/1.0",
        "reference_run_id": reference["reasoning_run_manifest"]["run_id"],
        "ablated_run_id": ablated["reasoning_run_manifest"]["run_id"],
        "ablation_scope": ablated_summary["ablation_scope"],
        "fixed_rule_outputs_identical": fixed_outputs_identical,
        "baseline_candidates": reference_summary["baseline_candidates"],
        "typed_baseline_evaluations": reference_summary["typed_baseline_evaluations"],
        "reference_evolved_candidates": reference_summary["evolved_candidates"],
        "ablated_evolved_candidates": ablated_summary["evolved_candidates"],
        "action_driven_candidate_delta": (
            reference_summary["evolved_candidates"] - ablated_summary["evolved_candidates"]
        ),
        "reference_feedback_requests": reference_summary["feedback_requests"],
        "ablated_feedback_requests": ablated_summary["feedback_requests"],
        "reference_state_changed_candidates": reference_summary["baseline_state_changed_candidates"],
        "ablated_state_changed_candidates": ablated_summary["baseline_state_changed_candidates"],
        "candidate_count_effect_is_deterministic": fixed_outputs_identical,
        "scientific_state_improvement_established": False,
        "causal_performance_claim_allowed": False,
        "external_adjudication_labels_available": False,
        "external_validation": False,
        "interpretation": "Evolution actions add review candidates and obligations. The present replay does not demonstrate improved scientific states or mineral-attribution accuracy.",
        "automatic_writeback": False,
        "writeback_eligible": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discovery-dir", type=Path, required=True)
    parser.add_argument("--ablated-discovery-dir", type=Path, help="optional action-ablated replay for a deterministic comparison")
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    discovery = args.discovery_dir.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    library = _load(args.library)
    run_manifest = _load(discovery / "reasoning_run_manifest.json")
    baseline = _load(discovery / "baseline_comparison.json")["summary"]
    evolved = _load(discovery / "evolved_candidates.json")
    protocol = build_validation_protocol(library, run_manifest, baseline)
    packet, private_key, review_protocol = build_blind_review(evolved)
    ablation_comparison = None
    if args.ablated_discovery_dir is not None:
        ablated_dir = args.ablated_discovery_dir.resolve()
        reference = {
            "discovery_summary": _load(discovery / "discovery_summary.json"),
            "reasoning_run_manifest": run_manifest,
            "typed_baseline_evaluations": _load(discovery / "typed_baseline_evaluations.json"),
        }
        ablated = {
            "discovery_summary": _load(ablated_dir / "discovery_summary.json"),
            "reasoning_run_manifest": _load(ablated_dir / "reasoning_run_manifest.json"),
            "typed_baseline_evaluations": _load(ablated_dir / "typed_baseline_evaluations.json"),
        }
        ablation_comparison = build_ablation_comparison(reference, ablated)
        _write(out / "ablation_comparison.json", ablation_comparison)
        for arm in protocol["arms"]:
            if arm["arm_id"] == "typed_no_feedback_evolution":
                arm["execution_status"] = "executed_descriptively"
                arm["evidence_ref"] = "ablation_comparison.json"
        protocol["action_ablation"] = ablation_comparison
    _write(out / "validation_protocol.json", protocol)
    _write(out / "review_protocol.json", review_protocol)
    for slot in ("A", "B"):
        _write(out / f"reviewer_packet_{slot}.json", {
            "schema": REVIEW_SCHEMA,
            "reviewer_slot": slot,
            "instructions": review_protocol,
            "items": packet,
        })
    _write(out / "answer_key_private.json", {
        "schema": REVIEW_SCHEMA,
        "access": "private_adjudication_only_not_for_reviewers",
        "items": private_key,
        "writeback_eligible": False,
    })
    next_requirements = [
        "author_freeze_of_validation_protocol",
        "independent_reviewer_assignment_without_answer_key_access",
        "entry_level_external_holdout",
    ]
    if ablation_comparison is None:
        next_requirements.insert(2, "typed_no_feedback_evolution_replay")
    states = collections.Counter(_typed_state(item) for item in evolved)
    summary = {
        "schema": "spectral-validation-protocol-summary/1.0",
        "baseline_candidates": baseline["baseline_candidates"],
        "typed_baseline_evaluations": baseline["typed_baseline_evaluations"],
        "descriptive_state_changed_candidates": baseline["state_changed_candidates"],
        "feedback_history_matched": baseline["symmetry"]["feedback_history_matched"],
        "causal_attribution_allowed": False,
        "action_ablation": None if ablation_comparison is None else {
            "fixed_rule_outputs_identical": ablation_comparison["fixed_rule_outputs_identical"],
            "action_driven_candidate_delta": ablation_comparison["action_driven_candidate_delta"],
            "scientific_state_improvement_established": False,
        },
        "blind_review_items": len(packet),
        "blind_review_states": dict(sorted(states.items())),
        "expert_verdicts_received": 0,
        "external_holdout_results": 0,
        "external_validation": False,
        "automatic_writeback": False,
        "next_requirements": next_requirements,
    }
    _write(out / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
