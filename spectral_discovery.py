#!/usr/bin/env python3
"""Local migration of Co-Scientist/Robin-style scientific workflow patterns.

This is a deterministic, synchronous supervisor for the current corpus scale.
It keeps persistent run state, executes independent alternative-centre Finch
reanalysis and sensitivity trajectories, creates non-destructive evolution
candidates, and stops when further progress requires external evidence. It is
not a claim to reproduce either Nature system's LLM or laboratory capabilities.
"""
import argparse
import collections
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))
import mechanism_audit as mechanism
import reasoning_run_manifest as RRM
import spectral_agent_bridge as SAB
import spectral_proposition_engine as SPE

SCHEMA = "spectral-discovery-run/2.0"
DEFAULT_NOISE_MULTIPLIERS = (2.0, 3.0, 4.0)
DEFAULT_CENTER_TOLERANCES = (0.01, 0.02, 0.03)


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _candidate_decision(state):
    """Map typed observation states to review decisions without confirmation."""
    if state in {"support_on_qualified_record", "weak_support_on_qualified_record"}:
        return "candidate_supported_not_confirmed"
    if state in {
        "ratio_observation_available_for_review",
        "region_observation_available_for_review",
        "peak_observation_available_for_review",
        "edge_observation_available_for_review",
        "series_observation_available_for_review",
    }:
        return "observation_available_for_review_not_confirmed"
    if state in {"not_observed_on_qualified_record", "absence_not_detected_above_threshold"}:
        return "qualified_non_detection_not_physical_absence"
    if state == "absence_contradicted_by_detected_band":
        return "contradicted"
    return "unresolved_or_review_required"


def _alternative_feature(candidate):
    """Construct an in-memory band target; never register it in the library."""
    return {
        "uid": f"EVOLVE_{candidate['id']}",
        "feature_type": "band",
        "value_kind": "point",
        "polarity": "present",
        "wavelength": candidate["center"],
        "interval": None,
        "status": "geometry_unresolved",
        "reason": "alternative_center_candidate_not_library_adjudicated",
        "sentence_ids": [candidate["sentence_id"]] if candidate.get("sentence_id") else [],
        "semantic": candidate.get("source_text"),
        "computed_semantic": None,
        "source": {},
        "vector": {},
        "spectral_fingerprint": {"parts": []},
        "attributions": [],
        "modifiers": [],
    }


def _registered_feature(candidate, sample):
    """Resolve a parent candidate to an existing typed feature when possible."""
    proposition = SAB._candidate_proposition(candidate, sample)
    features = sample.get("features") or []
    by_uid = {feature.get("uid"): feature for feature in features}
    for uid in proposition.get("basis_uids") or []:
        if uid in by_uid:
            return by_uid[uid]
    center = candidate.get("center")
    sentence_id = candidate.get("sentence_id")
    if not isinstance(center, (int, float)):
        return None
    matches = []
    for feature in features:
        if feature.get("wavelength") != center:
            continue
        sentence_ids = feature.get("sentence_ids") or []
        if sentence_id and sentence_ids and sentence_id not in sentence_ids:
            continue
        matches.append(feature)
    return matches[0] if len(matches) == 1 else None


def _typed_parent_evaluation(candidate, sample, repository):
    """Evaluate a registered parent or fail visibly without inventing a target."""
    feature = _registered_feature(candidate, sample)
    if feature is None:
        return {
            "state": "unresolved_registered_typed_target_not_found",
            "typed_engine_executed": False,
            "independent_validation": False,
            "writeback_eligible": False,
        }
    result = SPE.evaluate_feature(sample, feature, repository)
    result["typed_engine_executed"] = True
    result["validation_role"] = "registered_feature_replay_not_independent_validation"
    return result


def _typed_initial_evaluation(candidate, sample, repository):
    """Evaluate one initial candidate under the default typed-rule arm."""
    if candidate.get("label") == "alternative_center":
        result = SPE.evaluate_feature(sample, _alternative_feature(candidate), repository)
        result["typed_engine_executed"] = True
        result["validation_role"] = "alternative_center_default_replay_not_independent_validation"
        return result
    return _typed_parent_evaluation(candidate, sample, repository)


def _typed_state(item):
    if item.get("after", {}).get("state"):
        return item["after"]["state"]
    typed = item.get("typed_evaluation") or {}
    return typed.get("evaluation", typed).get("state", "unresolved")


def _baseline_comparison(candidates, evolved, samples, repository):
    """Compare fixed-rule and evolved states without causal superiority claims."""
    evaluations = []
    by_candidate = {}
    for candidate in candidates:
        result = _typed_initial_evaluation(candidate, samples[candidate["entry"]], repository)
        state = result.get("evaluation", result).get("state", "unresolved")
        row = {
            "candidate_id": candidate["id"],
            "entry": candidate["entry"],
            "label": candidate["label"],
            "state": state,
            "typed_evaluation": result,
            "writeback_eligible": False,
        }
        evaluations.append(row)
        by_candidate[candidate["id"]] = row
    transitions = []
    for item in evolved:
        parent = by_candidate.get(item["parent_candidate_id"])
        if parent is None:
            continue
        after = _typed_state(item)
        transitions.append({
            "candidate_id": item["id"],
            "parent_candidate_id": item["parent_candidate_id"],
            "entry": item["entry"],
            "before_typed_state": parent["state"],
            "after_typed_state": after,
            "state_changed": parent["state"] != after,
            "causal_attribution_allowed": False,
            "writeback_eligible": False,
        })
    states = collections.Counter(row["state"] for row in evaluations)
    return {
        "evaluations": evaluations,
        "transitions": transitions,
        "summary": {
            "schema": "spectral-baseline-comparison/1.0",
            "baseline_arm": "typed_fixed_rules",
            "evolution_arm": "typed_evolution_candidates",
            "baseline_candidates": len(evaluations),
            "typed_baseline_evaluations": sum(bool(row["typed_evaluation"].get("typed_engine_executed")) for row in evaluations),
            "baseline_states": dict(sorted(states.items())),
            "unresolved_registered_typed_target_not_found": states.get("unresolved_registered_typed_target_not_found", 0),
            "evaluated_transition_candidates": len(transitions),
            "state_changed_candidates": sum(row["state_changed"] for row in transitions),
            "symmetry": {
                "same_input_candidates": True,
                "same_default_parameters": True,
                "same_deterministic_tools": True,
                "candidate_pool_matched": True,
                "feedback_history_matched": False,
                "external_adjudication_labels_available": False,
            },
            "causal_attribution_allowed": False,
            "mineral_attribution_accuracy_computed": False,
            "independent_validation": False,
            "writeback_eligible": False,
        },
    }


def _sensitivity_trajectory(candidate_id, result):
    evaluation = result["evaluation"]
    return {
        "noise_multiplier": result["noise_multiplier"],
        "center_tolerance_um": result["center_tolerance_um"],
        "state": evaluation["state"],
        "decision": _candidate_decision(evaluation["state"]),
        "records": evaluation.get("records") or [],
        "evidence": evaluation.get("evidence"),
        "typed_evaluation": result,
        "trajectory_role": "parameter_sensitivity",
        "independence_claim": "not_independent",
        "majority_vote_used": False,
    }


def reanchor_alternative(candidate, results, cards_dir, noise_multipliers=DEFAULT_NOISE_MULTIPLIERS, center_tolerances=DEFAULT_CENTER_TOLERANCES, *, sample, repository=None):
    """Evaluate an alternative centre through the current typed engine.

    ``results`` is retained only for call compatibility with the legacy replay;
    it is never used to derive the new state.  All trajectories are same-
    implementation parameter sensitivity, not independent validation.
    """
    repository = repository or SPE.CardRepository(cards_dir)
    feature = _alternative_feature(candidate)
    sensitivity = SPE.evaluate_feature_sensitivity(
        sample, feature, repository,
        noise_multipliers=noise_multipliers,
        center_tolerances=center_tolerances,
    )
    trajectories = [
        _sensitivity_trajectory(candidate["id"], result)
        for result in sensitivity["trajectories"]
    ]
    default = next(
        item for item in trajectories
        if item["noise_multiplier"] == 3.0 and item["center_tolerance_um"] == 0.02
    )
    default_result = default["typed_evaluation"]
    states = sensitivity["states"]
    parent_state = SAB.evidence_state(candidate.get("evidence"))
    return {
        "schema": SCHEMA,
        "id": SAB._stable_id("reanchored", candidate["id"], "typed-finch-2.0"),
        "parent_candidate_id": candidate["id"],
        "new_version_of": candidate["id"],
        "entry": candidate["entry"],
        "sentence_id": candidate["sentence_id"],
        "target": candidate["target"],
        "center": candidate["center"],
        "label": "alternative_center_reanchored",
        "source_text": candidate["source_text"],
        "proposition": "band_observation",
        "mechanism_hypothesis": candidate.get("mechanism_hypothesis"),
        "before": {
            "state": parent_state,
            "status_basis": "inherited_from_target_anchor",
        },
        "after": {
            "state": default["state"],
            "decision_state": default["decision"],
            "status_basis": "typed_alternative_center_counterfactual",
            "H_state": "not_independently_evaluated",
        },
        "evidence": default["evidence"],
        "decision": default["decision"],
        "typed_evaluation": default_result,
        "typed_sensitivity": sensitivity,
        "reflection": {
            "alternative_center_counterfactual_evaluated": True,
            "typed_engine_executed": True,
            "legacy_execution_used_for_state": False,
            "validation_role": "same_pipeline_parameter_sensitivity",
            "independent_validation": False,
            "mechanism_attribution": "not_independently_evaluated",
            "target_observation_may_remain_unresolved": True,
            "sensitivity_review_required": len(states) > 1,
        },
        "source_card": default_result.get("source_card"),
        "trajectories": trajectories,
        "sensitivity_states": states,
        "writeback_eligible": False,
        "requires": "human_adjudication",
    }


def _evolution_candidates(actions, candidates, samples, repository):
    """Create typed review candidates without replacing their parents."""
    by_id = {candidate["id"]: candidate for candidate in candidates}
    evolved = []
    for action in actions:
        parent = by_id.get(action.get("candidate_id"))
        if action["type"] == "review_competing_mechanisms":
            for mechanism_candidate in action.get("candidates") or []:
                evolved.append({
                    "schema": SCHEMA,
                    "id": SAB._stable_id("mechanism", action["candidate_id"], mechanism_candidate),
                    "parent_candidate_id": action["candidate_id"],
                    "new_version_of": None,
                    "entry": action["entry"],
                    "sentence_id": action.get("sentence_id"),
                    "label": "mechanism_review_candidate",
                    "proposition": "mechanism_attribution",
                    "mechanism_hypothesis": mechanism_candidate,
                    "decision": "unresolved",
                    "typed_evaluation": {
                        "state": "not_applicable_mechanism_attribution",
                        "typed_engine_executed": False,
                        "independent_validation": False,
                        "writeback_eligible": False,
                    },
                    "reflection": {
                        "band_observation_state": "dual_window_review_flag",
                        "same_curve_and_phase_established": False,
                        "typed_evaluation_state": "not_applicable_mechanism_attribution",
                        "legacy_execution_used_for_state": False,
                        "independent_validation": False,
                        "mechanism_attribution": "not_independently_evaluated",
                    },
                    "writeback_eligible": False,
                    "requires": "human_adjudication_and_independent_structural_evidence",
                })
        elif parent is not None:
            proposition = SAB._candidate_proposition(parent, samples.get(parent["entry"]))
            legacy_point_presence = proposition["type"] == "band_observation" and proposition["polarity"] == "present"
            label = "quality_review_candidate" if legacy_point_presence else "proposition_type_review_candidate"
            typed = _typed_parent_evaluation(parent, samples[parent["entry"]], repository)
            typed_state = typed.get("evaluation", typed).get("state", "unresolved")
            typed_engine_executed = bool(typed.get("typed_engine_executed"))
            evolved.append({
                "schema": SCHEMA,
                "id": SAB._stable_id("quality", action["candidate_id"], action["type"], "typed-2.0"),
                "parent_candidate_id": parent["id"],
                "new_version_of": parent["id"],
                "entry": parent["entry"],
                "sentence_id": parent.get("sentence_id"),
                "target": parent["target"],
                "center": parent["center"],
                "label": label,
                "proposition": proposition["type"],
                "polarity": proposition["polarity"],
                "mechanism_hypothesis": parent.get("mechanism_hypothesis"),
                "before": {"decision": parent["decision"], "state": SAB.evidence_state(parent.get("evidence"))},
                "after": {
                    "decision": "unresolved_pending_requested_evidence",
                    "observation_state": typed_state,
                    "decision_state": _candidate_decision(typed_state),
                    "H_state": "not_independently_evaluated",
                },
                "evidence": parent.get("evidence"),
                "decision": "unresolved_pending_requested_evidence",
                "typed_evaluation": typed,
                "reflection": {
                    "requested_action": action["type"],
                    "legacy_evidence_scope": "single_band_presence_only" if legacy_point_presence else "legacy_evidence_not_type_specific",
                    "legacy_execution_used_for_state": False,
                    "typed_engine_executed": typed_engine_executed,
                    "typed_evaluation_state": typed_state,
                    "type_specific_evaluation_required": not typed_engine_executed,
                    "validation_role": "registered_feature_replay_not_independent_validation",
                    "independent_validation": False,
                    "mechanism_attribution": "not_independently_evaluated",
                },
                "writeback_eligible": False,
                "requires": "human_adjudication",
            })
    return evolved


def _rank_for_review(evolved):
    """Order review work, not mineral truth or discovery probability."""
    priority = {
        "alternative_center_reanchored": 0,
        "quality_review_candidate": 1,
        "proposition_type_review_candidate": 2,
        "mechanism_review_candidate": 3,
    }
    ordered = sorted(evolved, key=lambda item: (
        priority.get(item["label"], 99),
        item["entry"], item["label"], item.get("center") or 0.0, item["id"],
    ))
    return [
        {
            "review_priority": index,
            "candidate_id": item["id"],
            "parent_candidate_id": item["parent_candidate_id"],
            "label": item["label"],
            "reason": item["reflection"],
            "scientific_truth_rank": False,
            "elo_or_btl_executed": False,
        }
        for index, item in enumerate(ordered, 1)
    ]


def run_local_workflow(results, candidates, actions, library, summary, cards_dir, *, source_report_dir=None, library_path=None, ablation_scope=None):
    """Execute one typed, evidence-bounded cycle and persist its run ledger."""
    bridge = SAB.build_bridge(results, candidates, actions, library, summary)
    samples = {sample["entry"]: sample for sample in library["samples"]}
    repository = SPE.CardRepository(cards_dir)
    alternatives = [candidate for candidate in candidates if candidate["label"] == "alternative_center"]
    reanchored = [
        reanchor_alternative(
            candidate, results, cards_dir,
            sample=samples[candidate["entry"]], repository=repository,
        )
        for candidate in alternatives
    ]
    evolved = reanchored + _evolution_candidates(actions, candidates, samples, repository)
    baseline = _baseline_comparison(candidates, evolved, samples, repository)
    review_ranking = _rank_for_review(evolved)
    sensitivity = {
        item["id"]: item["sensitivity_states"]
        for item in reanchored
    }
    meta = {
        "schema": SCHEMA,
        "candidate_count_before_evolution": len(candidates),
        "evolved_candidate_count": len(evolved),
        "total_candidate_objects": len(candidates) + len(evolved),
        "alternative_center_reanchor_count": len(reanchored),
        "typed_alternative_evaluations": len(reanchored),
        "typed_parent_evaluations": sum(
            bool(item.get("typed_evaluation", {}).get("typed_engine_executed"))
            for item in evolved if item["label"] != "alternative_center_reanchored"
        ),
        "sensitivity_states": sensitivity,
        "feedback_patterns": bridge["role_views"]["co_scientist"]["meta_review"]["directives"],
        "next_generation_constraints": [
            "do_not_regenerate_identical_candidates_without_new_evidence",
            "human_proposition_audit_precedes_headline_recomputation",
            "alternative_support_does_not_repair_target_observation",
            "mechanism_candidates_require_same_curve_phase_and_independent_structural_evidence",
            "new_evolved_candidates_must_reenter_typed_reflection",
            "sensitivity_trajectories_are_not_independent_validation",
        ],
        "automatic_writeback": False,
        "attribution_accuracy_established": False,
        "fine_tuning_or_backpropagation_executed": False,
    }
    run_state = {
        "schema": SCHEMA,
        "iteration": 1,
        "ablation_scope": ablation_scope or "none",
        "status": "awaiting_external_feedback",
        "completed_stages": [
            "research_plan", "generation", "reflection", "proximity",
            "typed_fixed_rule_baseline", "typed_finch_reanalysis", "evolution",
            "review_ranking", "meta_review", "run_manifest", "failure_ledger",
        ],
        "context_memory": {
            "library_revision": summary.get("library_revision"),
            "evaluation_library_revision": library["version_control"]["revision"],
            "ablation_scope": ablation_scope or "none",
            "input_sha256": summary.get("input_sha256", {}),
            "resume_requires_same_snapshot": True,
        },
        "stop_reason": "further_iterations_require_independent_feedback_or_new_measurements",
        "next_iteration": {
            "allowed": False,
            "unlock_conditions": [
                "validated_append_only_feedback_package",
                "human_adjudication_of_current_evolved_candidates",
                "explicit_new_research_plan_snapshot",
            ],
        },
        "received_feedback_count": 0,
        "automatic_writeback": False,
    }
    output = dict(bridge)
    output.update({
        "finch_reanalysis": reanchored,
        "evolved_candidates": evolved,
        "typed_baseline_evaluations": baseline["evaluations"],
        "baseline_comparison": {
            "transitions": baseline["transitions"],
            "summary": baseline["summary"],
        },
        "review_ranking": review_ranking,
        "discovery_meta_review": meta,
        "run_state": run_state,
    })

    manifest_trajectories = []
    failure_events = []
    for item in reanchored:
        for index, trajectory in enumerate(item["trajectories"]):
            manifest_trajectories.append(RRM.trajectory(
                item["id"], "parameter_sensitivity", trajectory["state"],
                {
                    "noise_multiplier": trajectory["noise_multiplier"],
                    "center_tolerance_um": trajectory["center_tolerance_um"],
                },
                f"finch_reanalysis/{item['id']}/trajectories/{index}",
            ))
        if len(item["sensitivity_states"]) > 1:
            failure_events.append(RRM.failure_event(
                "trajectory_disagreement", item["id"],
                "States differ within the declared parameter grid: " + ", ".join(item["sensitivity_states"]),
            ))
    for item in evolved:
        typed_state = item.get("reflection", {}).get("typed_evaluation_state")
        if typed_state == "unresolved_registered_typed_target_not_found":
            failure_events.append(RRM.failure_event(
                "source_sentence_or_routing_mismatch", item["id"],
                "No unique registered feature matches the parent candidate; no synthetic target was inferred.",
            ))
    for request in bridge["lab_feedback_requests"]:
        failure_events.append(RRM.failure_event(
            "human_candidate_triage", request["candidate_id"],
            f"Human feedback remains {request['status']}; candidate outcomes cannot be attributed to autonomous ranking alone.",
        ))
    failure_events.append(RRM.failure_event(
        "model_generated_unverified", "all_evolved_candidates",
        f"{len(evolved)} evolved objects remain candidates requiring typed evaluation and human review.",
    ))
    failure_events.append(RRM.failure_event(
        "external_validation_missing", "run",
        "No independent output review, external holdout, or orthogonal implementation was executed in this run.",
    ))
    human_handoffs = [
        {
            "feedback_request_id": request["feedback_request_id"],
            "candidate_id": request["candidate_id"],
            "actor": "human",
            "status": request["status"],
            "independent_evidence_received": request["independent_evidence_received"],
            "writeback_eligible": False,
        }
        for request in bridge["lab_feedback_requests"]
    ]
    inputs = [
        {
            "role": "source_candidate_report",
            "path": str(source_report_dir) if source_report_dir is not None else "in_memory_test_input",
            "declared_input_sha256": summary.get("input_sha256", {}),
        },
        {
            "role": "library_snapshot",
            "path": str(library_path) if library_path is not None else "in_memory_library",
            "revision": library["version_control"]["revision"],
            "sha256": RRM.file_sha256(library_path) if library_path is not None else None,
        },
        {
            "role": "card_record_repository",
            "path": str(cards_dir),
            "hash_scope": "record_provenance_embedded_in_typed_evaluations",
        },
    ]
    stages = [
        {
            "name": stage,
            "actor": "deterministic",
            "status": "completed",
            "validation_role": "parameter_sensitivity" if stage == "typed_finch_reanalysis" else "same_pipeline_replay",
        }
        for stage in run_state["completed_stages"]
    ]
    run_id = SAB._stable_id(
        "typed-discovery-run", summary.get("input_sha256", {}),
        library["version_control"], inputs[1]["sha256"],
        [candidate["id"] for candidate in candidates],
        [action.get("candidate_id") for action in actions],
    )
    manifest = RRM.build_manifest(
        run_id, inputs, stages, manifest_trajectories, human_handoffs,
        failure_events,
        {
            "llm_calls": 0,
            "external_agent_system_executed": False,
            "human_work_seconds": "not_measured",
            "local_execution_wall_clock_seconds": "not_measured_to_preserve_deterministic_replay",
            "token_usage": "not_applicable_no_llm",
            "monetary_cost": "not_measured",
            "full_workflow_cost_established": False,
        },
        run_state["context_memory"],
    )
    output["reasoning_run_manifest"] = manifest
    output["failure_ledger"] = {
        "schema": "spectral-failure-ledger/1.0",
        "events": failure_events,
        "event_count": len(failure_events),
        "all_trajectories_retained": True,
        "negative_results_suppressed": False,
        "writeback_eligible": False,
    }
    counts = collections.Counter(item["label"] for item in evolved)
    output["discovery_summary"] = {
        "schema": SCHEMA,
        "initial_candidates": len(candidates),
        "evolution_action_count": len(actions),
        "ablation_scope": ablation_scope or "none",
        "proximity_edges": len(bridge["proximity_edges"]),
        "alternative_center_reanchor_count": len(reanchored),
        "typed_alternative_evaluations": len(reanchored),
        "typed_parent_evaluations": meta["typed_parent_evaluations"],
        "baseline_candidates": baseline["summary"]["baseline_candidates"],
        "typed_baseline_evaluations": baseline["summary"]["typed_baseline_evaluations"],
        "baseline_state_changed_candidates": baseline["summary"]["state_changed_candidates"],
        "baseline_causal_attribution_allowed": False,
        "sensitivity_trajectories_per_alternative": len(DEFAULT_NOISE_MULTIPLIERS) * len(DEFAULT_CENTER_TOLERANCES),
        "manifest_trajectory_count": len(manifest_trajectories),
        "failure_event_count": len(failure_events),
        "evolved_candidates": len(evolved),
        "evolved_candidate_types": dict(sorted(counts.items())),
        "review_work_items": len(bridge["review_work_queue"]),
        "feedback_requests": len(bridge["lab_feedback_requests"]),
        "received_feedback": 0,
        "next_iteration_allowed": False,
        "external_co_scientist_or_robin_executed": False,
        "external_validation": False,
        "automatic_writeback": False,
        "attribution_accuracy_established": False,
        "boundary": "One typed local evidence-bounded cycle was executed. Sensitivity trajectories are not independent validation. No new measurement, independent expert verdict, LLM tournament, or library writeback was executed.",
    }
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir", type=Path, required=True)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--cards-dir", type=Path, default=mechanism.CARD_DIR)
    parser.add_argument("--ablate-evolution-actions", action="store_true", help="Replay with the evolution-action list empty; all other inputs stay fixed")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    report = args.report_dir.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    output = run_local_workflow(
        _load(report / "checks.json"),
        _load(report / "candidates.json"),
        [] if args.ablate_evolution_actions else _load(report / "evolution_actions.json"),
        _load(args.library),
        _load(report / "summary.json"),
        args.cards_dir.resolve(),
        source_report_dir=report,
        library_path=args.library.resolve(),
        ablation_scope="evolution_actions_empty" if args.ablate_evolution_actions else None,
    )
    for name, value in output.items():
        (out / f"{name}.json").write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8", newline="\n",
        )
    manifest = {
        "schema": SCHEMA,
        "source_report_dir": str(report),
        "files": sorted(f"{name}.json" for name in output),
        "input_directory_modified": False,
        "main_library_modified": False,
        "external_agent_system_executed": False,
    }
    (out / "discovery_run.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8", newline="\n",
    )
    print(json.dumps(output["discovery_summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
