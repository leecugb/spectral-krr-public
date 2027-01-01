#!/usr/bin/env python3
"""Replay diagnostic decision chains on project cases and synthetic controls."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import alunite_reasoning as AR
import diagnostic_decision as DD

TETRACORDER = (
    "Clark et al. 2003, JGR 108(E12), 5131, doi:10.1029/2002JE001847; "
    "diagnostic regions PDF p.2/journal 5-2 §2.1 [9]-[10]; "
    "required versus optional features p.11/journal 5-11 §2.7 [43]-[44]; "
    "non-assignment p.4 [15] and p.10 [36]"
)


def rule_registry():
    return {
        "schema": DD.SCHEMA,
        "source": TETRACORDER,
        "rules": [
            {
                "id": "alunite_relative_depth_observation",
                "H_candidate": "CU98-5C has lower matched-band depth than CU91-217G1",
                "source": "Project CU98-5C S02 and CU91-217G1 S02; ordered diagnostic structure from Tetracorder 2003",
                "ordered_stages": [
                    {"observation": "matched_depth_comparison", "required": True},
                    {"observation": "instrument_geometry", "required": True},
                    {"observation": "raw_CR_position_alignment", "required": False},
                ],
                "writeback_eligible": False,
            },
            {
                "id": "alunite_relative_temperature_hypothesis",
                "H_candidate": "CU98-5C formed at lower relative crystallization temperature than CU91-217G1",
                "source": "Project expert temperature statement; G1 condition requires Al deficiency",
                "ordered_stages": [
                    {"observation": "matched_depth_comparison", "required": True},
                    {"observation": "instrument_geometry", "required": True},
                    {"observation": "raw_CR_position_alignment", "required": False},
                    {"observation": "Al_deficiency", "required": True},
                    {"observation": "independent_temperature_evidence", "required": True},
                ],
                "writeback_eligible": False,
            },
            {
                "id": "goethite_underlayer_phase_hypothesis",
                "H_candidate": "Goethite coating with an independently supported underlying jarosite phase",
                "source": "Project Goethite progressive expert model; Clark 1999 §6.1 supports only the general coating principle",
                "ordered_stages": [
                    {"observation": "transmission_edge", "required": True},
                    {"observation": "weak_2.265_band", "required": True},
                    {"observation": "coating_scope", "required": False},
                    {"observation": "independent_phase_evidence", "required": True},
                ],
                "writeback_eligible": False,
            },
            {
                "id": "rare_earth_water_attribution_hypothesis",
                "H_candidate": "1.4/1.9 µm bands are uniquely attributable to water or hydroxyl in a rare-earth sample",
                "source": "Clark 1999 §3.1.1 and §3.2.1; Praseodymium_Oxide GDS35 S09 competing explanation",
                "ordered_stages": [
                    {"observation": "same_record_water_pair", "required": True},
                    {"observation": "rare_earth_electronic_review", "required": True},
                    {"observation": "independent_phase_evidence", "required": True},
                ],
                "writeback_eligible": False,
            },
        ],
    }


def alunite_observations(result):
    temperature = result["temperature"]
    controls = temperature.get("required_controls") or {}
    comparisons = temperature.get("comparisons") or []
    return {
        "matched_depth_comparison": DD.observation(
            "satisfied" if temperature.get("qualified_comparison_count") else "evidence_missing",
            qualified_count=temperature.get("qualified_comparison_count", 0),
        ),
        "instrument_geometry": DD.observation(
            "satisfied" if controls.get("matched_instrument_and_geometry") == "satisfied" else "evidence_missing",
            measured_state=controls.get("matched_instrument_and_geometry"),
        ),
        "raw_CR_position_alignment": DD.observation(
            "satisfied" if comparisons and all(row.get("position_compatible") for row in comparisons) else "evidence_missing",
        ),
        "Al_deficiency": DD.observation(
            "satisfied" if controls.get("Al_deficiency") == "satisfied" else "evidence_missing",
            measured_state=controls.get("Al_deficiency"),
        ),
        "independent_temperature_evidence": DD.observation(
            "satisfied" if controls.get("independent_temperature_evidence") == "satisfied" else "evidence_missing",
            measured_state=controls.get("independent_temperature_evidence"),
        ),
    }


def goethite_observations(library, repository):
    import spectral_proposition_engine as SPE
    sample = next(sample for sample in library["samples"] if sample["entry"] == "Goethite MPCMA2-C M-Crsgrad2")
    features = {feature["uid"]: feature for feature in sample["features"]}
    edge = SPE.evaluate_feature(sample, features["F007"], repository)
    weak = SPE.evaluate_feature(sample, features["F009"], repository)
    return {
        "transmission_edge": DD.presence_observation(edge, entry=sample["entry"], uid="F007"),
        "weak_2.265_band": DD.presence_observation(weak, entry=sample["entry"], uid="F009"),
        "coating_scope": DD.guard_observation(weak, "coating_optical_thickness"),
        "independent_phase_evidence": DD.observation("evidence_missing", resolution="independent_structural_evidence_not_supplied"),
    }


def rare_earth_observations(library, repository):
    import spectral_proposition_engine as SPE
    sample = next(sample for sample in library["samples"] if sample["entry"] == "Praseodymium_Oxide GDS35")
    candidates = [
        feature for feature in sample["features"]
        if feature.get("feature_type") == "band" and isinstance(feature.get("wavelength"), (int, float))
        and abs(feature["wavelength"] - 1.4) <= 0.06
    ]
    if not candidates:
        return {
            "same_record_water_pair": DD.observation("evidence_missing", resolution="no_1.4um_target_feature"),
            "rare_earth_electronic_review": DD.observation("evidence_missing"),
            "independent_phase_evidence": DD.observation("evidence_missing"),
        }
    feature = min(candidates, key=lambda item: abs(item["wavelength"] - 1.4))
    result = SPE.evaluate_feature(sample, feature, repository)
    return {
        "same_record_water_pair": DD.guard_observation(result, "water_hydroxyl_pair", entry=sample["entry"], uid=feature["uid"]),
        "rare_earth_electronic_review": DD.guard_observation(result, "water_rare_earth_competition", entry=sample["entry"], uid=feature["uid"]),
        "independent_phase_evidence": DD.observation("evidence_missing", resolution="independent_structural_evidence_not_supplied"),
    }


def synthetic_controls():
    rule = {
        "id": "synthetic_required_optional_and_NOT_control",
        "H_candidate": "synthetic candidate only",
        "source": "Tetracorder required/optional/NOT decision structure; no mineral claim",
        "ordered_stages": [
            {"observation": "primary_diagnostic", "required": True},
            {"observation": "secondary_required", "required": True},
            {"observation": "optional_corroboration", "required": False},
            {"observation": "NOT_feature_absence", "required": False, "role": "competing_veto"},
        ],
        "writeback_eligible": False,
    }
    base = {
        "primary_diagnostic": DD.observation("satisfied"),
        "secondary_required": DD.observation("satisfied"),
        "optional_corroboration": DD.observation("evidence_missing"),
        "NOT_feature_absence": DD.observation("satisfied"),
    }
    cases = {"all_required_pass_optional_missing_allowed": base}
    cases["optional_support_cannot_rescue_required_missing"] = dict(base, primary_diagnostic=DD.observation("evidence_missing"), optional_corroboration=DD.observation("satisfied"))
    cases["required_violation_cannot_be_outvoted"] = dict(base, primary_diagnostic=DD.observation("violated"), optional_corroboration=DD.observation("satisfied"))
    cases["NOT_feature_conflict_remains_unresolved"] = dict(base, NOT_feature_absence=DD.observation("violated"))
    cases["not_applicable_scope_is_explicit"] = dict(base, secondary_required=DD.observation("not_applicable"))
    evaluations = [DD.evaluate_rule(rule, observations) for observations in cases.values()]
    return {
        "schema": "diagnostic-synthetic-controls/1.0",
        "rule": rule,
        "cases": [{"case_id": case_id, **evaluation} for case_id, evaluation in zip(cases, evaluations)],
        "boundary": "Synthetic execution controls only; no mineral labels or accuracy estimates.",
    }


def evaluate_library(library, repository):
    registry = rule_registry()
    observations = {
        "alunite_relative_depth_observation": alunite_observations(AR.evaluate_entry(library, AR.INTERMEDIATE)),
        "goethite_underlayer_phase_hypothesis": goethite_observations(library, repository),
        "rare_earth_water_attribution_hypothesis": rare_earth_observations(library, repository),
    }
    observations["alunite_relative_temperature_hypothesis"] = observations["alunite_relative_depth_observation"]
    result = DD.evaluate_registry(registry, observations)
    result["summary"]["library_revision"] = library["version_control"]["revision"]
    result["summary"]["source_basis"] = repository.source_basis
    result["summary"]["main_library_modified"] = False
    result["summary"]["boundary"] = "Ordered diagnostic controls, not Tetracorder equivalence, independent validation or mineral-attribution accuracy."
    return {
        "registry": registry,
        "observations": observations,
        "evaluations": result["evaluations"],
        "synthetic_controls": synthetic_controls(),
        "summary": result["summary"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--cards-dir", type=Path, default=ROOT / "sample_parse_cards_20261022" / "sample_parse_cards")
    parser.add_argument("--usgs-dir", type=Path, default=ROOT / "usgs_splib07")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    import spectral_proposition_engine as SPE
    library = json.loads(args.library.read_text(encoding="utf-8"))
    repository = SPE.OfficialRecordRepository(args.cards_dir, args.usgs_dir)
    result = evaluate_library(library, repository)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    for name, value in result.items():
        DD.write_json(out / f"{name}.json", value)
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
