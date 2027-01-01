#!/usr/bin/env python3
"""Independently recount expert-calibration artifacts without importing evaluators."""
import argparse
import collections
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def read(directory, name):
    prefix = "calibration_" if (directory / "calibration_summary.json").is_file() else ""
    return json.loads((directory / f"{prefix}{name}.json").read_text(encoding="utf-8"))


def audit(directory):
    references = read(directory, "references")
    exclusions = read(directory, "exclusions")
    evaluations = read(directory, "evaluations")
    summary = read(directory, "summary")
    identities = [(row["identity"]["entry"], row["identity"]["uid"]) for row in references]
    evaluation_identities = [(row["identity"]["entry"], row["identity"]["uid"]) for row in evaluations]
    recomputed = {
        "reference_count": len(references),
        "checkbox_checked_valid_feature_count": sum(
            bool(row.get("fingerprint_available_checkbox_checked")) for row in references
        ),
        "default_checkbox_valid_feature_count": sum(
            bool(row.get("card_runtime_default_checkbox_checked")) for row in references
        ),
        "explicit_checkbox_valid_feature_count": sum(
            bool(row.get("fingerprint_available_explicit_field_checked")) for row in references
        ),
        "checkbox_and_prior_reference_overlap_count": sum(
            bool(row.get("fingerprint_available_checkbox_checked")) and bool(row.get("prior_adjudicated_ok_reference"))
            for row in references
        ),
        "prior_adjudicated_reference_without_checkbox_count": sum(
            bool(row.get("prior_adjudicated_ok_reference")) and not row.get("fingerprint_available_checkbox_checked")
            for row in references
        ),
        "checkbox_only_valid_feature_count": sum(
            bool(row.get("fingerprint_available_checkbox_checked")) and not row.get("prior_adjudicated_ok_reference")
            for row in references
        ),
        "checkbox_checked_status_counts": dict(sorted(collections.Counter(
            str(row.get("reference_status")) for row in references
            if row.get("fingerprint_available_checkbox_checked")
        ).items())),
        "expert_valid_spectral_feature_count": sum(
            row.get("expert_feature_validity") == "valid_spectral_feature" for row in references
        ),
        "expert_valid_semantics_count": sum(
            row.get("expert_semantic_validity") == "valid_expert_semantics" for row in references
        ),
        "semantic_validity_unresolved_count": sum(bool(row.get("semantic_validity_unresolved")) for row in evaluations),
        "sentence_anchored_reference_count": sum(bool(row.get("resolved_sentence_anchor")) for row in references),
        "adjudicated_reference_without_sentence_anchor_count": sum(not row.get("resolved_sentence_anchor") for row in references),
        "feature_validity_unresolved_count": sum(bool(row.get("feature_validity_unresolved")) for row in evaluations),
        "algorithmic_replay_unresolved_count": sum(bool(row.get("algorithmic_replay_unresolved")) for row in evaluations),
        "excluded_from_calibration_count": len(exclusions),
        "reference_identities_unique": len(identities) == len(set(identities)),
        "evaluation_identities_match_references": identities == evaluation_identities,
        "all_features_accounted_for": len(references) + len(exclusions) == summary["features"],
        "baseline_sha256": hashlib.sha256(canonical(references).encode("utf-8")).hexdigest(),
        "reference_feature_types": dict(sorted(collections.Counter(
            row["source_proposition"]["feature_type"] for row in references
        ).items())),
        "reference_sensors": dict(sorted(collections.Counter(
            row["source_record"]["sensor"] for row in references
        ).items())),
        "record_mapping_basis_counts": dict(sorted(collections.Counter(
            row["source_record"].get("record_mapping_basis", "feature_source_record") for row in references
        ).items())),
        "exclusion_reasons": dict(sorted(collections.Counter(
            row["primary_reason"] for row in exclusions
        ).items())),
        "calibration_classes": dict(sorted(collections.Counter(row["calibration_class"] for row in evaluations).items())),
        "position_resolved_by_actual_saved_fingerprint_count": sum(
            (row.get("position_reconciliation") or {}).get("resolved_by_actual_saved_fingerprint") is True
            for row in evaluations
        ),
        "position_nominal_target_offset_above_0.02um_retained_count": sum(
            (row.get("position_reconciliation") or {}).get("resolved_by_actual_saved_fingerprint") is True
            and (row.get("position_reconciliation") or {}).get("nominal_target_within_generic_0.02um_tolerance") is False
            for row in evaluations
        ),
        "declared_record_states": dict(sorted(collections.Counter(row["declared_record_state"] for row in evaluations).items())),
        "record_scope_changed_state_count": sum(row["record_scope_changed_state"] is True for row in evaluations),
        "native_scope_comparison_missing_count": sum(not row["record_scope_comparison_performed"] for row in evaluations),
        "official_samples_changed_state_count": sum(row["official_samples_changed_state"] is True for row in evaluations),
        "official_source_records_loaded": sum(bool(row["official_provenance"]) for row in evaluations),
        "fingerprint_integrity_valid_count": sum(row["fingerprint_integrity"]["all_recorded_and_hash_valid"] for row in evaluations),
        "fingerprint_integrity_error_count": sum(not row["fingerprint_integrity"]["all_recorded_and_hash_valid"] for row in evaluations),
        "exact_band_replay_states": dict(sorted(collections.Counter(
            row["exact_band_replay"]["status"] for row in evaluations
        ).items())),
        "exact_band_continuum_method_mismatch_count": sum(
            row["exact_band_replay"].get("status") == "replayed"
            and not row["exact_band_replay"].get("continuum_method_match") for row in evaluations
        ),
        "exact_band_replay_within_diagnostic_tolerance_count": sum(
            row["exact_band_replay"].get("status") == "replayed"
            and row["exact_band_replay"].get("within_diagnostic_numeric_tolerance") for row in evaluations
        ),
        "exact_band_replay_numeric_mismatch_count": sum(
            row["exact_band_replay"].get("status") == "replayed"
            and not row["exact_band_replay"].get("within_diagnostic_numeric_tolerance") for row in evaluations
        ),
        "exact_edge_replay_states": dict(sorted(collections.Counter(
            (row.get("saved_fingerprint_replay") or {}).get("status") for row in evaluations
            if row.get("feature_type") in {"edge", "transmission_edge", "inflection"}
        ).items())),
        "exact_edge_replay_numeric_mismatch_count": sum(
            row.get("feature_type") in {"edge", "transmission_edge", "inflection"}
            and (row.get("saved_fingerprint_replay") or {}).get("status") == "replayed"
            and not row["saved_fingerprint_replay"].get("within_diagnostic_numeric_tolerance")
            for row in evaluations
        ),
        "execution_error_count": sum(bool(row["execution_error"]) for row in evaluations),
        "card_execution_error_count": sum(bool(row["card_execution_error"]) for row in evaluations),
    }
    comparison_fields = [
        "reference_count", "excluded_from_calibration_count", "all_features_accounted_for",
        "checkbox_checked_valid_feature_count", "default_checkbox_valid_feature_count",
        "explicit_checkbox_valid_feature_count", "checkbox_and_prior_reference_overlap_count",
        "prior_adjudicated_reference_without_checkbox_count", "checkbox_only_valid_feature_count",
        "checkbox_checked_status_counts",
        "expert_valid_spectral_feature_count", "expert_valid_semantics_count", "sentence_anchored_reference_count",
        "semantic_validity_unresolved_count",
        "adjudicated_reference_without_sentence_anchor_count", "feature_validity_unresolved_count",
        "algorithmic_replay_unresolved_count",
        "baseline_sha256", "reference_feature_types", "reference_sensors", "record_mapping_basis_counts", "exclusion_reasons",
        "calibration_classes", "declared_record_states", "record_scope_changed_state_count",
        "position_resolved_by_actual_saved_fingerprint_count",
        "position_nominal_target_offset_above_0.02um_retained_count",
        "native_scope_comparison_missing_count", "official_samples_changed_state_count",
        "official_source_records_loaded", "fingerprint_integrity_valid_count",
        "fingerprint_integrity_error_count", "exact_band_replay_states",
        "exact_band_continuum_method_mismatch_count",
        "exact_band_replay_within_diagnostic_tolerance_count",
        "exact_band_replay_numeric_mismatch_count", "exact_edge_replay_states",
        "exact_edge_replay_numeric_mismatch_count", "execution_error_count",
        "card_execution_error_count",
    ]
    comparisons = {field: recomputed[field] == summary[field] for field in comparison_fields}
    comparisons.update({
        "reference_identities_unique": recomputed["reference_identities_unique"],
        "evaluation_identities_match_references": recomputed["evaluation_identities_match_references"],
        "all_checkbox_checked_features_included": (
            recomputed["checkbox_checked_valid_feature_count"] == summary["library_checkbox_checked_feature_count"]
            and summary["all_checkbox_checked_features_included"]
        ),
        "validity_basis_declared_for_every_reference": all(row.get("feature_validity_basis") for row in references),
        "all_references_have_valid_expert_semantics": (
            recomputed["expert_valid_semantics_count"] == len(references)
            and recomputed["semantic_validity_unresolved_count"] == 0
            and all(not row.get("algorithmic_replay_unresolved_implies_semantic_invalid") for row in evaluations)
            and all(not row.get("expert_semantic_validity_is_external_H_confirmation") for row in evaluations)
            and all(
                candidate.get("state") == "expert_adjudicated_semantic_candidate_not_independently_verified"
                and candidate.get("unique_H_confirmed") is False
                for row in references for candidate in row["source_proposition"].get("attribution_candidates") or []
            )
        ),
        "all_references_are_expert_valid_B_features": (
            recomputed["expert_valid_spectral_feature_count"] == len(references)
            and recomputed["feature_validity_unresolved_count"] == 0
            and all(not row.get("algorithmic_replay_unresolved_implies_feature_invalid") for row in evaluations)
            and all(not row.get("expert_validity_proves_H_identity_or_mechanism") for row in evaluations)
        ),
        "governance_flags_closed": not any((
            summary["accuracy_estimated"], summary["external_validation"],
            summary["verdicts_change_support"], summary["main_library_modified"],
            summary["writeback_eligible"], summary["automatic_runtime_thresholds_invented"],
        )),
    })
    if summary.get("reference_policy") == "saved_geometry_checkbox_and_expert_semantics_v1":
        comparisons["strict_checkbox_semantic_pairs"] = all(
            row.get("fingerprint_available_checkbox_checked") is True
            and row["source_proposition"]["feature_type"] != "ratio"
            and (row["source_proposition"].get("expert_text_immutable") or "").strip()
            for row in references
        )
    return {
        "schema": "expert-calibration-independent-audit/1.0",
        "source": str(directory.resolve()),
        "method": "JSON identities and counters only; no calibration or proposition-engine imports",
        "recomputed": recomputed,
        "comparisons": comparisons,
        "all_comparisons_pass": all(comparisons.values()),
        "scientific_validation": False,
        "source_library_modified": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = audit(args.directory)
    text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8", newline="\n")
    print(text, end="")


if __name__ == "__main__":
    main()
