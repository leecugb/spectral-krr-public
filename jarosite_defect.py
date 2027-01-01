#!/usr/bin/env python3
"""Jarosite H2O/H3O+ shoulder and defect-chemistry reasoning.

The source sentence supplies two distinct, conditional hypotheses:
F001 at 1.93 um is an H2O-related absorption linked to possible Fe deficiency
with charge-compensating protonated OH; F002 at 1.97 um is a weak long-side
shoulder linked to possible minor H3O+ in the alkali site.  Isovalent H3O+ for
K+ substitution is not, by itself, charge compensation for an Fe3+ vacancy.

Only spectral B is computed here.  Site occupancy, defect abundance and the
coupled charge-compensation mechanism remain unconfirmed without independent
chemical and structural evidence.  No source text or library object is written.
"""
import argparse
import collections
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))
import analyze as A
import inference_reproduction as IR
import spectral_semantics as SS
import specialized_geometry as SG

ENTRY = "Jarosite GDS732 K 200CSyn6hr"
PARENT_UID = "F001"
FEATURE_UID = "F002"
PARENT_CENTER_UM = 1.93
SHOULDER_CENTER_UM = 1.97
RULE_ID = "jarosite_hydronium_fe_defect_coupling"
EXECUTION_TYPE = "jarosite_hydronium_shoulder_observation"
EVALUATION_METHOD = "parent_relative_H2O_H3O_shoulder_v1"

REFERENCE_CANDIDATES = (
    {
        "entry": "Jarosite GDS636 K Pena",
        "uid": "F004",
        "role": "same_family_natural_K_jarosite_unlabeled_candidate",
        "chemistry_control_status": "A_site_and_Fe_site_defect_chemistry_not_supplied",
        "cross_instrument_depth_comparison_allowed": False,
    },
    {
        "entry": "Jarosite GDS98 K 90C Syn",
        "uid": "F001",
        "role": "synthetic_K_jarosite_cross_instrument_unlabeled_candidate",
        "chemistry_control_status": "A_site_and_Fe_site_defect_chemistry_not_supplied",
        "cross_instrument_depth_comparison_allowed": False,
    },
)


def defect_semantics():
    """Return the source-faithful respectively mapping without proving H."""
    return {
        "source_sentence": "S01",
        "source_typography_normalized_only_in_semantics": {"OH 2": "H2O", "H 3 O": "H3O+"},
        "F001": {
            "B": "H2O_related_absorption_at_1.93um",
            "species_candidate": "H2O_from_protonated_OH",
            "H_candidate": "Fe3+_deficiency_with_charge_compensating_protonated_OH",
            "site": "Fe_site_defect_and_OH_protonation",
            "H_state": "not_independently_evaluated",
        },
        "F002": {
            "B": "weak_long_wavelength_shoulder_at_1.97um_relative_to_F001",
            "species_candidate": "H3O+",
            "H_candidate": "minor_hydronium_component_in_alkali_site",
            "site": "alkali_A_site",
            "H_state": "not_independently_evaluated",
        },
        "charge_boundary": "H3O+_for_K+_is_isovalent_A_site_substitution_not_Fe3+_vacancy_charge_compensation",
        "coupled_H_candidate": "Fe_site_defect_and_A_site_hydronium_may_coexist_but_require_separate_evidence",
        "spectral_stoichiometry_boundary": "K_jarosite_like_band_pattern_does_not_certify_stoichiometric_site_occupancy",
        "ordinary_phase_mixture_model_implied": False,
        "absolute_defect_or_hydronium_abundance_allowed": False,
        "writeback_eligible": False,
    }


def _candidate_state(candidate, parent_qualified, parent_leakage, geometry_qualified):
    if not parent_qualified:
        return "shoulder_unresolved_parent_band_conditions"
    if parent_leakage:
        return "shoulder_unresolved_parent_leakage"
    if not geometry_qualified:
        return "shoulder_unresolved_geometry_or_position"
    raw_interior = not candidate.get("raw_at_endpoint")
    if candidate["status"] == "ok" and raw_interior:
        return "shoulder_detected_candidate"
    if candidate["status"] == "ok":
        return "shoulder_unresolved_raw_minimum_at_endpoint"
    if candidate["status"] == "noise_level" and raw_interior:
        return "shoulder_not_significant_below_threshold"
    if candidate["status"] == "noise_level":
        return "shoulder_unresolved_raw_endpoint_below_threshold"
    return "shoulder_unresolved_geometry_or_position"


def evaluate_shoulder(packet, curves, noise_multiplier=3.0, center_tolerance=0.02, half_window=0.025):
    """Evaluate F002 relative to F001 while keeping both defect hypotheses open."""
    source = packet.get("measured_observation", {}).get("source") or {}
    source_record = source.get("record")
    selected = [
        (record, raw) for record, raw in sorted(curves.items())
        if source_record is None or record == source_record
    ]
    records = []
    for record, raw in selected:
        x, y, input_qa = A.clean_with_qa(raw["x"], raw["y"])
        if not x:
            continue
        sigma = A.noise_sigma(y)
        median = sorted(y)[len(y) // 2] or 1.0
        floor = max(0.003, noise_multiplier * sigma / median)
        parent = SG.anchored_contiguous(
            x, y, input_qa, PARENT_CENTER_UM, floor,
            half_window=0.025, center_tolerance=center_tolerance,
        )
        candidate = SG.anchored_contiguous(
            x, y, input_qa, SHOULDER_CENTER_UM, floor,
            half_window=half_window, center_tolerance=center_tolerance,
        )
        parent_qualified = parent["status"] == "ok" and parent["position_compatible"]
        center_valid = SG.finite_center(candidate.get("center"))
        parent_leakage = abs(candidate["center"] - PARENT_CENTER_UM) <= center_tolerance if center_valid else False
        long_side = candidate["center"] > PARENT_CENTER_UM if center_valid else False
        position_compatible = candidate["position_compatible"] and long_side and not parent_leakage if center_valid else False
        geometry_qualified = candidate["geometry_status_before_noise"] == "ok" and position_compatible
        state = _candidate_state(candidate, parent_qualified, parent_leakage, geometry_qualified)
        record_availability = parent.get("diagnostic_availability") if parent.get("diagnostic_availability") != "applicable" else candidate.get("diagnostic_availability")
        records.append({
            "record": record,
            "sensor": raw.get("sensor"),
            "measurement": raw.get("measurement"), "input_qa": input_qa,
            "diagnostic_availability": record_availability,
            "status": state,
            "record_state": state,
            "observation_qualified": state in {
                "shoulder_detected_candidate", "shoulder_not_significant_below_threshold",
            },
            "position_compatible": position_compatible,
            "parent_uid": PARENT_UID,
            "parent_target_um": PARENT_CENTER_UM,
            "parent_status": parent["status"],
            "parent_CR_center_um": parent["center"],
            "parent_raw_center_um": parent["raw_band_pos"],
            "parent_depth": parent["depth"],
            "parent_endpoints_um": parent["endpoints"],
            "parent_qualified": parent_qualified,
            "candidate": {
                "target_um": SHOULDER_CENTER_UM,
                "CR_center_um": candidate["center"],
                "raw_center_um": candidate["raw_band_pos"],
                "depth": candidate["depth"],
                "depth_floor": floor,
                "endpoints_um": candidate["endpoints"],
                "candidate_status": candidate["status"],
                "geometry_status_before_noise": candidate["geometry_status_before_noise"],
                "position_compatible": position_compatible,
                "parent_leakage": parent_leakage,
                "long_side_of_parent": long_side,
                "geometry_qualified": geometry_qualified,
                "raw_minimum_interior": not candidate.get("raw_at_endpoint"),
                "raw_at_endpoint": candidate.get("raw_at_endpoint"),
                "state": state,
                "species_candidate": "H3O+",
                "site_candidate": "alkali_A_site",
                "detected_above_threshold": candidate["status"] == "ok" and geometry_qualified,
                "shoulder_shape_uniquely_proves_hydronium": False,
            },
            "H_state": "not_independently_evaluated",
        })
    if any(row["record_state"] == "shoulder_detected_candidate" for row in records):
        state = "shoulder_detected_candidate_requires_review"
    elif records and all(row["record_state"] == "shoulder_not_significant_below_threshold" for row in records):
        state = "shoulder_not_significant_below_threshold"
    elif len(records) == 1:
        state = records[0]["record_state"]
    elif records and len({row["record_state"] for row in records}) == 1:
        state = records[0]["record_state"]
    elif records:
        state = "shoulder_unresolved_mixed_record_conditions"
    else:
        state = "shoulder_unresolved_no_qualified_record"
    return {
        "state": state,
        "B_state": state,
        "H_state": "not_independently_evaluated",
        "parent_uid": PARENT_UID,
        "feature_uid": FEATURE_UID,
        "side": "long_wavelength",
        "relative_band_order": "1.97um_candidate_is_longward_of_1.93um_parent",
        "parent_band_absence_implied": False,
        "parent_band_evaluated_separately": True,
        "source_weak_shoulder_statement_preserved": True,
        "current_unresolved_state_contradicts_source": False,
        "records": records,
        "defect_semantics": defect_semantics(),
        "Fe_deficiency_proven": False,
        "H3O_alkali_site_proven": False,
        "coupled_charge_compensation_proven": False,
        "hydronium_content_estimate": None,
        "Fe_deficiency_estimate": None,
        "detection_limit_calibration": "missing",
        "independent_chemical_structural_evidence": "not_supplied",
        "noise_multiplier": noise_multiplier,
        "center_tolerance_um": center_tolerance,
        "half_window_um": half_window,
        "independent_phase_validation": False,
        "mechanism_evaluated": False,
        "writeback_eligible": False,
        "boundary": "Spectral shoulder significance is B only. H3O+ A-site substitution and Fe deficiency with protonated-OH compensation remain separate conditional H candidates.",
    }


def evaluate_sensitivity(sample, feature, repository):
    packet = SS.build_packet(sample, feature)
    curves = repository.curves(sample["entry"])["curves"]
    trajectories = [
        evaluate_shoulder(
            packet, curves, noise_multiplier=noise,
            center_tolerance=tolerance, half_window=half_window,
        )
        for noise in (2.0, 3.0, 4.0)
        for tolerance in (0.01, 0.02, 0.03)
        for half_window in (0.015, 0.025, 0.04, 0.05)
    ]
    return {
        "schema": "jarosite-defect-shoulder-sensitivity/1.0",
        "trajectories": trajectories,
        "state_counts": dict(sorted(collections.Counter(row["state"] for row in trajectories).items())),
        "trajectory_count": len(trajectories),
        "majority_vote_is_truth": False,
        "writeback_eligible": False,
    }


def evaluate_reference_candidates(library, repository, noise_multiplier=3.0, half_window=0.025):
    """Replay unlabeled same-family references without calling them gold controls."""
    samples = {sample["entry"]: sample for sample in library["samples"]}
    rows = []
    for reference in REFERENCE_CANDIDATES:
        sample = samples[reference["entry"]]
        feature = next(feature for feature in sample["features"] if feature["uid"] == reference["uid"])
        record = feature["source"]["record"]
        raw = repository.curves(sample["entry"])["curves"][record]
        x, y = A.clean(raw["x"], raw["y"])
        sigma = A.noise_sigma(y)
        median = sorted(y)[len(y) // 2] or 1.0
        floor = max(0.003, noise_multiplier * sigma / median)
        targets = {}
        for label, target in (("H2O_1.93um", PARENT_CENTER_UM), ("H3O_shoulder_1.97um", SHOULDER_CENTER_UM)):
            result = A.anchored_band(
                x, y, target, floor,
                half_window=half_window, center_tolerance=0.02,
            )
            targets[label] = {
                "status": result["status"],
                "depth": result["depth"],
                "CR_center_um": result["center"],
                "raw_center_um": result["raw_band_pos"],
                "endpoints_um": result["endpoints"],
                "raw_at_endpoint": result.get("raw_at_endpoint"),
                "depth_floor": floor,
            }
        rows.append({
            **reference,
            "record": record,
            "sensor": feature["source"]["sensor"],
            "measurement": feature["source"]["measurement"],
            "targets": targets,
            "positive_or_negative_gold_control": False,
            "detection_does_not_identify_defect_chemistry": True,
            "non_detection_does_not_prove_physical_absence": True,
        })
    return rows


def evaluate_case(library, repository):
    sample = next(sample for sample in library["samples"] if sample["entry"] == ENTRY)
    feature = next(feature for feature in sample["features"] if feature["uid"] == FEATURE_UID)
    packet = SS.build_packet(sample, feature)
    curves = repository.curves(ENTRY)["curves"]
    default = evaluate_shoulder(packet, curves)
    sensitivity = evaluate_sensitivity(sample, feature, repository)
    references = evaluate_reference_candidates(library, repository)
    summary = {
        "schema": "jarosite-defect-reasoning-audit/1.0",
        "rule_id": RULE_ID,
        "candidate_id": "IRC_109b4b2f90a4ac01",
        "library_revision": library["version_control"]["revision"],
        "scientific_content_sha256": IR.content_sha256(library),
        "source_basis": repository.source_basis,
        "default_state": default["state"],
        "H_state": "not_independently_evaluated",
        "sensitivity_trajectories": sensitivity["trajectory_count"],
        "sensitivity_state_counts": sensitivity["state_counts"],
        "reference_candidates": len(references),
        "reference_candidates_are_gold_controls": False,
        "Fe_deficiency_proven": False,
        "H3O_alkali_site_proven": False,
        "coupled_charge_compensation_proven": False,
        "absolute_defect_abundance_estimates": 0,
        "writeback_eligible_objects": 0,
        "main_library_modified": False,
        "boundary": "Expert-given defect hypotheses are formalized, not independently validated. No band or shoulder uniquely proves Fe deficiency, H3O+ occupancy or abundance.",
    }
    return {
        "evaluation": default,
        "semantic_model": defect_semantics(),
        "sensitivity": sensitivity,
        "reference_candidates": references,
        "summary": summary,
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
    result = evaluate_case(library, repository)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    for name, value in result.items():
        (out / f"{name}.json").write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8", newline="\n",
        )
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
