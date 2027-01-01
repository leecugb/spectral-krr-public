#!/usr/bin/env python3
"""Corpus-wide native, relation and adjudication reasoning without writeback.

Every sample receives native typed evaluation and current review context. Explicit
card relations additionally pass through the FM/DD loop. Quantitative constraints
remain optional and are never invented to make candidates pass.
"""
import argparse
import collections
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import fingerprint_reasoning as FR
import review_context as RC

SCHEMA = "spectral-corpus-reasoning/1.0"


def evaluate_corpus(library, cards_dir, ledger_path, *, entries=None, constraints_by_entry=None,
                    use_card_relations=True, use_adjudication=True, use_expert_calibration=False,
                    usgs_dir=None):
    """Evaluate all selected cards while preserving per-card and per-feature failures."""
    if use_expert_calibration and not use_adjudication:
        raise ValueError("expert calibration requires explicit adjudication context")
    import spectral_proposition_engine as SPE

    selected = [sample for sample in library["samples"] if not entries or sample["entry"] in entries]
    selected_entries = {sample["entry"] for sample in selected}
    missing_entries = sorted(set(entries or []) - selected_entries)
    if missing_entries:
        raise ValueError(f"library entries not found: {missing_entries}")
    constraints_by_entry = constraints_by_entry or {}
    adjudication = {}
    adjudication_errors = []
    ledger = RC.ReviewLedger.from_source(ledger_path) if use_adjudication else None
    for sample in selected:
        if use_adjudication:
            entry = sample["entry"]
            try:
                adjudication[entry] = RC.load_adjudication_context(library, entry, ledger)
            except Exception as error:
                # Fail closed without review context: never invent a verdict or
                # substitute a default rationale. The failure is accounted below.
                adjudication_errors.append({
                    "entry": entry,
                    "error": str(error),
                    "error_type": type(error).__name__,
                    "reason": getattr(error, "reason", "adjudication_load_error"),
                    "row_number": getattr(error, "row_number", None),
                })

    native = SPE.evaluate_library(
        library, cards_dir, entries=selected_entries,
        adjudication_by_entry=adjudication,
        usgs_dir=usgs_dir,
    )
    calibration = None
    if use_expert_calibration:
        import expert_calibration as EC
        calibration_library = dict(library, samples=selected)
        calibration = EC.calibrate(
            calibration_library, cards_dir, ledger,
            native_evaluations=native["evaluations"],
            official_root=usgs_dir or (ROOT / "usgs_splib07" if (ROOT / "usgs_splib07").is_dir() else None),
            native_uses_official_records=usgs_dir is not None,
        )
    native_by_entry = collections.Counter()
    synergy = None
    if calibration is not None:
        import synergistic_reasoning as SR
        synergy = SR.evaluate_synergy(
            calibration_library, calibration["references"], calibration["evaluations"],
            native["evaluations"],
        )
    for row in native["evaluations"]:
        native_by_entry[row["identity"]["entry"]] += 1

    relation_results = []
    relation_errors = []
    relation_repository = SPE.OfficialRecordRepository(cards_dir, usgs_dir) if usgs_dir is not None else SPE.CardRepository(cards_dir)
    for sample in selected:
        entry = sample["entry"]
        try:
            result = FR.evaluate_sample(
                sample, relation_repository, None,
                constraints_by_uid=constraints_by_entry.get(entry) or {},
                adjudication_context=adjudication.get(entry),
                use_card_relations=use_card_relations,
            )
            relation_results.append(result)
        except Exception as error:
            relation_errors.append({"entry": entry, "error": str(error)})

    relation_states = collections.Counter()
    relation_issues = []
    compiled = 0
    unresolved = 0
    for result in relation_results:
        summary = result["summary"]
        compiled += summary["relation_contracts_compiled"]
        unresolved += summary["relation_contracts_unresolved"]
        relation_issues.extend(summary["relation_compilation_issues"])
        for evaluation in result["fingerprint_reasoning"]["evaluations"]:
            relation_states[evaluation["state"]] += 1

    feature_count = sum(len(sample.get("features") or []) for sample in selected)
    relation_candidates = [
        evaluation["rule_id"]
        for result in relation_results
        for evaluation in result["fingerprint_reasoning"]["evaluations"]
        if evaluation["state"] == "candidate_supported_not_confirmed"
    ]
    summary = {
        "schema": SCHEMA,
        "library_revision": library["version_control"]["revision"],
        "cards_selected": len(selected),
        "features_selected": feature_count,
        "native_evaluations": len(native["evaluations"]),
        "native_feature_errors": len(native["summary"]["errors"]),
        "native_states": native["summary"]["states"],
        "native_input_basis": native["summary"].get("input_basis"),
        "official_full_record_reasoning": usgs_dir is not None,
        "all_selected_features_accounted_for": len(native["evaluations"]) + len(native["summary"]["errors"]) == feature_count,
        "adjudication_enabled": bool(use_adjudication),
        "adjudication_samples_attempted": len(selected) if use_adjudication else 0,
        "adjudication_samples_loaded": len(adjudication),
        "adjudication_samples_with_errors": len(adjudication_errors),
        "adjudication_errors": adjudication_errors,
        "adjudication_samples_accounted_for": (
            len(adjudication) + len(adjudication_errors) == len(selected)
            if use_adjudication else True
        ),
        "adjudication_complete": bool(use_adjudication) and not adjudication_errors,
        "adjudication_samples_with_history_record": sum(
            bool(context["sample"].get("recorded")) for context in adjudication.values()
        ),
        "samples_with_current_review_history": sum(
            bool(context["sample"].get("recorded")) for context in adjudication.values()
        ),
        "features_with_current_adjudication": sum(
            feature["uid"] in (adjudication.get(sample["entry"], {}).get("features") or {})
            for sample in selected for feature in sample.get("features") or []
        ),
        "adjudication_rows_including_noncurrent_features": sum(
            len(context["features"]) for context in adjudication.values()
        ),
        "relation_samples_processed": len(relation_results),
        "relation_samples_with_errors": len(relation_errors),
        "relation_errors": relation_errors,
        "relation_contracts_compiled": compiled,
        "relation_contracts_unresolved": unresolved,
        "relation_compilation_issues": relation_issues,
        "relation_states": dict(sorted(relation_states.items())),
        "relation_candidate_rule_ids_for_review": relation_candidates,
        "native_evaluations_by_card_complete": all(
            native_by_entry[sample["entry"]] == len(sample.get("features") or [])
            for sample in selected if sample.get("features")
        ),
        "quantitative_constraints_invented": False,
        "expert_calibration_enabled": bool(use_expert_calibration),
        "expert_calibration_reference_count": calibration["summary"]["reference_count"] if calibration else 0,
        "expert_valid_spectral_feature_count": calibration["summary"].get("expert_valid_spectral_feature_count", 0) if calibration else 0,
        "expert_valid_semantics_count": calibration["summary"].get("expert_valid_semantics_count", 0) if calibration else 0,
        "expert_calibration_semantic_validity_unresolved_count": calibration["summary"].get("semantic_validity_unresolved_count", 0) if calibration else 0,
        "expert_reference_policy": calibration["summary"].get("reference_policy") if calibration else None,
        "checkbox_checked_valid_feature_count": calibration["summary"].get("checkbox_checked_valid_feature_count", 0) if calibration else 0,
        "all_checkbox_checked_features_included": calibration["summary"].get("all_checkbox_checked_features_included", False) if calibration else False,
        "expert_calibration_feature_validity_unresolved_count": calibration["summary"].get("feature_validity_unresolved_count", 0) if calibration else 0,
        "expert_calibration_algorithmic_replay_unresolved_count": calibration["summary"].get("algorithmic_replay_unresolved_count", 0) if calibration else 0,
        "expert_calibration_baseline_sha256": calibration["summary"]["baseline_sha256"] if calibration else None,
        "expert_calibration_classes": calibration["summary"]["calibration_classes"] if calibration else {},
        "expert_calibration_execution_errors": calibration["summary"]["execution_error_count"] if calibration else 0,
        "expert_calibration_numeric_mismatches": calibration["summary"]["exact_band_replay_numeric_mismatch_count"] if calibration else 0,
        "expert_calibration_edge_numeric_mismatches": calibration["summary"].get("exact_edge_replay_numeric_mismatch_count", 0) if calibration else 0,
        "expert_calibration_saved_fingerprint_position_resolved": calibration["summary"].get("position_resolved_by_actual_saved_fingerprint_count", 0) if calibration else 0,
        "expert_calibration_context_errors": calibration["summary"]["adjudication_or_card_context_error_count"] if calibration else 0,
        "expert_calibration_native_scope_comparison_missing": calibration["summary"]["native_scope_comparison_missing_count"] if calibration else 0,
        "expert_calibration_is_external_validation": False,
        "synergy_enabled": synergy is not None,
        "clay_nir_pairs": synergy["summary"]["clay_nir_pair_count"] if synergy else None,
        "clay_record_decisions": synergy["summary"]["clay_record_decisions"] if synergy else None,
        "genetic_source_group_count": synergy["summary"]["genetic_source_group_count"] if synergy else 0,
        "synergistic_group_count": synergy["summary"]["synergistic_group_count"] if synergy else 0,
        "multi_region_or_model_group_count": synergy["summary"]["multi_region_or_model_group_count"] if synergy else 0,
        "Hunt_Clark_constrained_group_count": synergy["summary"]["Hunt_Clark_constrained_group_count"] if synergy else 0,
        "synergy_confidence_is_probability": False,
        "synergy_cross_record_support_added": False,
        "verdicts_change_support": False,
        "rationales_automatically_become_rules": False,
        "confirmed_mineral_assignments": 0,
        "accuracy_estimated": False,
        "main_library_modified": False,
        "writeback_eligible_objects": 0,
    }
    return {
        "schema": SCHEMA,
        "native": native,
        "relations": relation_results,
        "adjudication": adjudication,
        "expert_calibration": calibration,
        "synergy": synergy,
        "summary": summary,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--cards-dir", type=Path, default=ROOT / "sample_parse_cards_20261022" / "sample_parse_cards")
    parser.add_argument("--ledger", type=Path, default=ROOT / "parse_review_ledger.csv")
    parser.add_argument("--entry", action="append", help="optional repeatable entry selection for controlled validation")
    parser.add_argument("--constraints", type=Path, help="optional JSON mapping entry → UID → explicit FM constraints")
    parser.add_argument("--usgs-dir", type=Path, help="official local splib07a root for full-record native, relation and calibration reasoning")
    parser.add_argument("--no-card-relations", action="store_true")
    parser.add_argument("--no-adjudication", action="store_true")
    parser.add_argument("--expert-calibration", action="store_true", help="calibrate explicit usable reviewed fingerprints on their declared source records")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    library = json.loads(args.library.read_text(encoding="utf-8"))
    constraints = json.loads(args.constraints.read_text(encoding="utf-8")) if args.constraints else {}
    result = evaluate_corpus(
        library, args.cards_dir, args.ledger, entries=args.entry,
        constraints_by_entry=constraints,
        use_card_relations=not args.no_card_relations,
        use_adjudication=not args.no_adjudication,
        use_expert_calibration=args.expert_calibration,
        usgs_dir=args.usgs_dir,
    )
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    values = {
        "native_summary": result["native"]["summary"],
        "native_evaluations": result["native"]["evaluations"],
        "relation_results": result["relations"],
        "adjudication": result["adjudication"],
        "summary": result["summary"],
    }
    for name, value in values.items():
        (out / f"{name}.json").write_text(
            json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
        )
    if result["expert_calibration"] is not None:
        for name in ("references", "exclusions", "evaluations", "profile", "summary"):
            (out / f"calibration_{name}.json").write_text(
                json.dumps(result["expert_calibration"][name], ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                encoding="utf-8", newline="\n",
            )
    if result["synergy"] is not None:
        for name in ("groups", "summary", "clay_records"):
            (out / f"synergy_{name}.json").write_text(
                json.dumps(result["synergy"][name], ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                encoding="utf-8", newline="\n",
            )
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
