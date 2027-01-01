#!/usr/bin/env python3
"""Run stratified, evidence-bounded evaluator controls without changing the library."""
import argparse
import collections
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import clark_rules as CR
import expert_reasoning as ER
import inference_reproduction as IR
import mechanism_audit as mechanism
import spectral_inference as SI
import spectral_proposition_engine as SPE
import spectral_semantics as SS


def evaluate_selected(library, repository):
    selected = {"ratio": [], "absence": [], "water_pair": [], "region_shape": []}
    errors = []
    for sample in library["samples"]:
        for feature in sample.get("features") or []:
            if feature.get("status") in {"excluded_sample", "no_spectrum_coverage"}:
                continue
            packet = SS.build_packet(sample, feature)
            proposition = packet["source_proposition"]
            kind = proposition["type"]
            wavelength = (proposition.get("target") or {}).get("wavelength")
            classes = []
            if kind == "band_depth_ratio":
                classes.append("ratio")
            if kind == "band_observation" and proposition.get("polarity") == "absent":
                classes.append("absence")
            elif proposition.get("polarity") == "absent":
                classes.append("absence")
            if kind in {"region_observation", "peak_observation", "edge_observation", "trend_observation"}:
                classes.append("region_shape")
            else:
                execution = ER.execution_scope(sample, feature, packet)
                if execution["execution_type"] in {"region_observation", "peak_observation", "edge_observation", "trend_observation"}:
                    classes.append("region_shape")
            pair_target = isinstance(wavelength, (int, float)) and (
                abs(wavelength - 1.4) <= 0.06 or abs(wavelength - 1.9) <= 0.06
            )
            water_text = CR._text(sample, feature, packet)
            if pair_target and (proposition.get("attribution_candidates") or "water" in water_text.lower() or "hydroxyl" in water_text.lower()):
                classes.append("water_pair")
            for class_name in classes:
                try:
                    result = SPE.evaluate_feature(sample, feature, repository)
                    selected[class_name].append(result)
                except Exception as error:
                    errors.append({"class": class_name, "entry": sample["entry"], "uid": feature["uid"], "error": str(error)})
    return selected, errors


def ratio_summary(rows):
    states = collections.Counter(row["evaluation"]["state"] for row in rows)
    guards = collections.Counter()
    for row in rows:
        guard = next(guard for guard in row["clark_context"]["guards"] if guard["rule_id"] == "ratio_artifact_control")
        guards[guard["status"]] += 1
    accepted = [row for row in rows if row["evaluation"].get("ratio_range_accepted")]
    independent = [
        row for row in rows
        if any(guard["rule_id"] == "ratio_artifact_control" and guard["status"] == "satisfied" for guard in row["clark_context"]["guards"])
    ]
    return {
        "evaluations": len(rows),
        "states": dict(sorted(states.items())),
        "guard_states": dict(sorted(guards.items())),
        "independent_continuum_controls": len(independent),
        "accepted_ratio_propositions": len(accepted),
        "positive_control_identities": [row["identity"] for row in independent],
        "accepted_identities": [row["identity"] for row in accepted],
    }


def water_summary(rows):
    triggered = []
    for row in rows:
        guards = [guard for guard in row["clark_context"]["guards"] if guard["rule_id"] == "water_hydroxyl_pair"]
        if guards:
            triggered.append((row, guards[0]))
    statuses = collections.Counter(guard["status"] for _, guard in triggered)
    return {
        "evaluations": len(rows),
        "triggered": len(triggered),
        "statuses": dict(sorted(statuses.items())),
        "qualified_real_record_pairs": sum(
            any(record.get("qualified_absorption_pair") for record in guard.get("pair_records", []))
            for _, guard in triggered
        ),
        "molecular_water_supported": sum(bool(guard.get("molecular_water_supported")) for _, guard in triggered),
        "hydroxyl_only_candidates": sum(bool(guard.get("hydroxyl_only_candidate")) for _, guard in triggered),
        "directional_states": dict(sorted(collections.Counter(guard.get("state") for _, guard in triggered).items())),
        "parameter_sets": sorted({
            (guard["noise_multiplier"], guard["center_tolerance_um"])
            for _, guard in triggered
        }),
        "triggered_identities": [row["identity"] for row, _ in triggered],
    }


def expert_summary(selected):
    unique = {}
    for rows in selected.values():
        for row in rows:
            identity = row["identity"]
            unique[(identity["entry"], identity["uid"])] = row
    rule_counts = collections.Counter()
    rule_states = collections.defaultdict(collections.Counter)
    combined = collections.Counter()
    reliability = 0
    tentative = 0
    for row in unique.values():
        context = row["expert_context"]
        combined[row["combined_guard_state"]] += 1
        reliability += bool(context["evidence_strength"]["reliability_sentence_ids"])
        tentative += "tentative" in context["evidence_strength"]["source_modalities"]
        for guard in context["guards"]:
            rule_counts[guard["rule_id"]] += 1
            rule_states[guard["rule_id"]][guard["status"]] += 1
    return {
        "unique_evaluated_propositions": len(unique),
        "rule_trigger_counts": dict(sorted(rule_counts.items())),
        "rule_states": {
            rule_id: dict(sorted(states.items()))
            for rule_id, states in sorted(rule_states.items())
        },
        "combined_guard_states": dict(sorted(combined.items())),
        "reliability_scoped_propositions": reliability,
        "tentative_source_propositions": tentative,
        "H_not_independently_evaluated": sum(row["H_state"] == "not_independently_evaluated" for row in unique.values()),
        "confidence_scores_computed": 0,
        "writeback_eligible_objects": 0,
    }


def negative_replay(replay_path, cards_dir):
    data = json.loads(replay_path.read_text(encoding="utf-8"))
    repository = SPE.CardRepository(cards_dir)
    rows = []
    for entry, value in data.items():
        curves = repository.curves(entry)["curves"]
        for check in value["checks"]:
            if "curves" not in check:
                continue
            legacy = SI.summarize_curve_evidence(check["curves"], decouple_negative=False)
            current_records = SPE._anchored_records(curves, check["wavelength"], 3.0, 0.02)
            decoupled = SI.summarize_curve_evidence(current_records, decouple_negative=True)
            rows.append({
                "entry": entry,
                "target_um": check["wavelength"],
                "legacy_state": legacy["filtered_state"],
                "decoupled_state": decoupled["filtered_state"],
                "decoupled_grade": decoupled["filtered_grade"],
                "non_detection_usable_count": decoupled["non_detection_usable_count"],
                "curve_count": decoupled["curve_count"],
            })
    return {
        "targets": len(rows),
        "legacy_unresolved": sum(row["legacy_state"] == "unresolved_no_qualified_record" for row in rows),
        "current_positive": sum(row["decoupled_grade"] >= 1 for row in rows),
        "decoupled_qualified_negative": sum(row["decoupled_state"] == "not_observed_on_qualified_record" for row in rows),
        "decoupled_unresolved": sum(row["decoupled_state"] == "unresolved_no_qualified_record" for row in rows),
        "changed_targets": sum(row["legacy_state"] != row["decoupled_state"] for row in rows),
        "rows": rows,
        "boundary": "Current geometry is recomputed on card records. Qualified non-detection is not physical absence and is not mineral-attribution accuracy evidence.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--cards-dir", type=Path, default=mechanism.CARD_DIR)
    parser.add_argument("--usgs-dir", type=Path, default=ROOT / "usgs_splib07")
    parser.add_argument("--replay", type=Path, default=ROOT / "reports" / "inference-rev1103-r1" / "checks.json")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    library = json.loads(args.library.read_text(encoding="utf-8"))
    repository = SPE.OfficialRecordRepository(args.cards_dir, args.usgs_dir)
    selected, errors = evaluate_selected(library, repository)
    ratio = ratio_summary(selected["ratio"])
    water = water_summary(selected["water_pair"])
    absence_states = collections.Counter(row["evaluation"]["state"] for row in selected["absence"])
    region_states = collections.Counter(row["evaluation"]["state"] for row in selected["region_shape"])
    negative = negative_replay(args.replay, args.cards_dir)
    corpus_totals = {"absence": 0, "region_peak_edge_trend": 0, "region_peak_edge_trend_eligible": 0, "expert_routed_behavior": 0}
    for sample in library["samples"]:
        for feature in sample.get("features") or []:
            proposition = SS.build_packet(sample, feature)["source_proposition"]
            if proposition.get("polarity") == "absent":
                corpus_totals["absence"] += 1
            if proposition["type"] in {"region_observation", "peak_observation", "edge_observation", "trend_observation"}:
                corpus_totals["region_peak_edge_trend"] += 1
                if feature.get("status") not in {"excluded_sample", "no_spectrum_coverage"}:
                    corpus_totals["region_peak_edge_trend_eligible"] += 1
            elif ER.execution_scope(sample, feature, SS.build_packet(sample, feature))["execution_type"] in {"region_observation", "peak_observation", "edge_observation", "trend_observation"}:
                corpus_totals["expert_routed_behavior"] += 1
    summary = {
        "schema": "stratified-evaluator-validation/1.1",
        "library_revision": library["version_control"]["revision"],
        "scientific_content_sha256": IR.content_sha256(library),
        "ratio": ratio,
        "water_hydroxyl": water,
        "absence": {
            "corpus_features": corpus_totals["absence"],
            "evaluations": len(selected["absence"]),
            "excluded_or_no_coverage": corpus_totals["absence"] - len(selected["absence"]),
            "states": dict(sorted(absence_states.items())),
        },
        "region_peak_edge_trend": {
            "corpus_features": corpus_totals["region_peak_edge_trend"],
            "eligible_source_features": corpus_totals["region_peak_edge_trend_eligible"],
            "excluded_or_no_coverage": corpus_totals["region_peak_edge_trend"] - corpus_totals["region_peak_edge_trend_eligible"],
            "expert_routed_additional_features": corpus_totals["expert_routed_behavior"],
            "evaluations": len(selected["region_shape"]),
            "states": dict(sorted(region_states.items())),
            "evaluation_methods": dict(sorted(collections.Counter(row["evaluation_method"] for row in selected["region_shape"]).items())),
            "execution_types": dict(sorted(collections.Counter(row["execution_type"] for row in selected["region_shape"]).items())),
            "specialized_shape_evaluated": sum(bool(row["evaluation"].get("specialized_shape_evaluated")) for row in selected["region_shape"]),
            "mechanism_evaluated": 0,
            "nonmonotonic_propositions": sum(bool(row["evaluation"].get("nonmonotonic_records")) for row in selected["region_shape"]),
            "specialized_shape_or_mechanism_evaluated": False,
        },
        "expert_reasoning": expert_summary(selected),
        "negative_replay": {key: value for key, value in negative.items() if key != "rows"},
        "errors": errors,
        "writeback_eligible_objects": 0,
        "main_library_modified": False,
        "independent_expert_validation": False,
        "mineral_attribution_accuracy_estimated": False,
        "boundary": "All eligible typed corpus features were evaluated as execution controls. Counts are not independent experiments, expert gold standards or accuracy estimates.",
    }
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    for name, rows in selected.items():
        (out / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (out / "negative_replay.json").write_text(json.dumps(negative, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
