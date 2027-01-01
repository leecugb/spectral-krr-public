#!/usr/bin/env python3
"""Parent-relative Chalcedony/opal OH-overtone shoulder reasoning.

When the phases coexist, the longer-wavelength opal OH first overtone overlaps
the Chalcedony 1.4211 um parent band and can form a long-wavelength shoulder.
A non-significant shoulder supports only a low-content/below-reliable-detection
candidate, never physical absence or an absolute abundance estimate.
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

ENTRY = "Chalcedony CU91-6A"
PARENT_UID = "F001"
FEATURE_UID = "F002"
RULE_ID = "chalcedony_opal_overlap_shoulder"
EXECUTION_TYPE = "shoulder_significance_observation"
REFERENCE_CONTROLS = (
    {
        "entry": "Opalized Tuff CU00-15E",
        "uid": "F002",
        "parent_center_um": 1.4087,
        "shoulder_center_um": 1.4602,
        "source_scope": "opal_or_cristobalite_not_unique_to_opal",
    },
    {
        "entry": "Hydrated Volcanic Glass CU01-4A",
        "uid": "F002",
        "parent_center_um": 1.4153,
        "shoulder_center_um": 1.4675,
        "source_scope": "opal_or_cristobalite_not_unique_to_opal",
    },
)


def evaluate_shoulder_significance(
    packet, curves, noise_multiplier=3.0, center_tolerance=0.02, half_window=0.025,
):
    """Evaluate a long-side shoulder without evaluating the parent as absent."""
    parent_target = packet["source_proposition"]["target"]["wavelength"]
    source = packet.get("measured_observation", {}).get("source") or {}
    source_record = source.get("record")
    selected = [(record, raw) for record, raw in sorted(curves.items()) if source_record is None or record == source_record]
    records = []
    for record, raw in selected:
        x, y, input_qa = A.clean_with_qa(raw["x"], raw["y"])
        if not x:
            continue
        sigma = A.noise_sigma(y)
        median = sorted(y)[len(y) // 2] or 1.0
        floor = max(0.003, noise_multiplier * sigma / median)
        parent = SG.anchored_contiguous(x, y, input_qa, parent_target, floor, center_tolerance=center_tolerance)
        parent_qualified = parent["status"] == "ok" and parent["position_compatible"]
        candidates = []
        for reference in REFERENCE_CONTROLS:
            target = reference["shoulder_center_um"]
            candidate = SG.anchored_contiguous(
                x, y, input_qa, target, floor,
                half_window=half_window, center_tolerance=center_tolerance,
            )
            center_valid = SG.finite_center(candidate.get("center"))
            parent_leakage = abs(candidate["center"] - parent_target) <= center_tolerance if center_valid else False
            long_side = candidate["center"] > parent_target if center_valid else False
            position_compatible = candidate["position_compatible"] and long_side and not parent_leakage if center_valid else False
            geometry_qualified = candidate["geometry_status_before_noise"] == "ok" and position_compatible
            detected = candidate["status"] == "ok" and geometry_qualified
            non_significant = candidate["status"] == "noise_level" and geometry_qualified
            state = (
                "shoulder_detected_candidate" if detected
                else "shoulder_not_significant_below_threshold" if non_significant
                else "shoulder_unresolved_parent_leakage" if parent_leakage
                else "shoulder_unresolved_geometry_or_position"
            )
            candidates.append({
                "reference_entry": reference["entry"],
                "reference_uid": reference["uid"],
                "reference_center_um": target,
                "candidate_center_um": candidate["center"],
                "raw_center_um": candidate["raw_band_pos"],
                "depth": candidate["depth"],
                "depth_floor": floor,
                "endpoints_um": candidate["endpoints"],
                "candidate_status": candidate["status"],
                "diagnostic_availability": candidate.get("diagnostic_availability"),
                "geometry_status_before_noise": candidate["geometry_status_before_noise"],
                "position_compatible": position_compatible,
                "parent_leakage": parent_leakage,
                "long_side_of_parent": long_side,
                "geometry_qualified": geometry_qualified,
                "detected_above_threshold": detected,
                "state": state,
                "reference_targets_are_not_independent_shoulders": True,
            })
        if not parent_qualified:
            record_state = "shoulder_unresolved_parent_band_conditions"
        elif any(row["detected_above_threshold"] for row in candidates):
            record_state = "shoulder_detected_candidate"
        elif candidates and all(row["state"] == "shoulder_not_significant_below_threshold" for row in candidates):
            record_state = "shoulder_not_significant_below_threshold"
        else:
            record_state = "shoulder_unresolved_geometry_or_position"
        record_availability = parent.get("diagnostic_availability")
        if record_availability == "applicable":
            record_availability = next((row["diagnostic_availability"] for row in candidates if row.get("diagnostic_availability") != "applicable"), "applicable")
        records.append({
            "record": record,
            "sensor": raw.get("sensor"),
            "measurement": raw.get("measurement"), "input_qa": input_qa,
            "diagnostic_availability": record_availability,
            "status": record_state,
            "observation_qualified": record_state in {"shoulder_detected_candidate", "shoulder_not_significant_below_threshold"},
            "position_compatible": all(row["position_compatible"] for row in candidates) if candidates else False,
            "parent_uid": PARENT_UID,
            "parent_target_um": parent_target,
            "parent_status": parent["status"],
            "parent_CR_center_um": parent["center"],
            "parent_raw_center_um": parent["raw_band_pos"],
            "parent_depth": parent["depth"],
            "parent_qualified": parent_qualified,
            "candidates": candidates,
            "record_state": record_state,
        })
    if any(row["record_state"] == "shoulder_detected_candidate" for row in records):
        state = "shoulder_detected_candidate_requires_review"
        h_state = "opal_or_cristobalite_attribution_unresolved"
    elif records and all(row["record_state"] == "shoulder_not_significant_below_threshold" for row in records):
        state = "shoulder_not_significant_below_threshold"
        h_state = "opal_low_content_or_below_reliable_detection_candidate"
    elif any(row["record_state"] == "shoulder_not_significant_below_threshold" for row in records):
        state = "shoulder_unresolved_mixed_record_conditions"
        h_state = "not_independently_evaluated"
    else:
        state = "shoulder_unresolved_no_qualified_record"
        h_state = "not_independently_evaluated"
    return {
        "state": state,
        "B_state": state,
        "H_state": h_state,
        "parent_uid": PARENT_UID,
        "parent_band_absence_implied": False,
        "parent_band_evaluated_separately": True,
        "side": "long_wavelength",
        "records": records,
        "reference_controls": list(REFERENCE_CONTROLS),
        "noise_multiplier": noise_multiplier,
        "center_tolerance_um": center_tolerance,
        "half_window_um": half_window,
        "physical_absence_proven": False,
        "absolute_content_estimate": None,
        "detection_limit_calibration": "missing",
        "cristobalite_state": "not_evaluated",
        "independent_phase_validation": False,
        "mechanism_evaluated": False,
        "discrete_band_assignment_implied": False,
        "writeback_eligible": False,
        "boundary": "Shoulder significance is an observation. Low opal content is an expert-given candidate H, not physical absence or a calibrated abundance estimate.",
    }


def evaluate_sensitivity(sample, feature, repository):
    packet = SS.build_packet(sample, feature)
    curves = repository.curves(sample["entry"])["curves"]
    trajectories = [
        evaluate_shoulder_significance(
            packet, curves, noise_multiplier=noise, half_window=half_window,
        )
        for noise in (2.0, 3.0, 4.0)
        for half_window in (0.015, 0.025, 0.04, 0.05)
    ]
    return {
        "schema": "chalcedony-opal-shoulder-sensitivity/1.0",
        "trajectories": trajectories,
        "state_counts": dict(sorted(collections.Counter(row["state"] for row in trajectories).items())),
        "trajectory_count": len(trajectories),
        "majority_vote_is_truth": False,
        "writeback_eligible": False,
    }


def evaluate_reference_controls(library, repository, noise_multiplier=3.0, half_window=0.025):
    samples = {sample["entry"]: sample for sample in library["samples"]}
    rows = []
    for reference in REFERENCE_CONTROLS:
        sample = samples[reference["entry"]]
        feature = next(feature for feature in sample["features"] if feature["uid"] == reference["uid"])
        raw = repository.curves(sample["entry"])["curves"][feature["source"]["record"]]
        x, y = A.clean(raw["x"], raw["y"])
        sigma = A.noise_sigma(y)
        median = sorted(y)[len(y) // 2] or 1.0
        floor = max(0.003, noise_multiplier * sigma / median)
        result = A.anchored_band(
            x, y, reference["shoulder_center_um"], floor,
            half_window=half_window, center_tolerance=0.02,
        )
        rows.append({
            **reference,
            "record": feature["source"]["record"],
            "sensor": feature["source"]["sensor"],
            "status": result["status"],
            "depth": result["depth"],
            "CR_center_um": result["center"],
            "raw_center_um": result["raw_band_pos"],
            "endpoints_um": result["endpoints"],
            "depth_floor": floor,
            "position_compatible": result["position_compatible"],
            "half_window_um": half_window,
            "positive_control_detection_is_not_guaranteed": True,
        })
    return rows


def evaluate_case(library, repository):
    sample = next(sample for sample in library["samples"] if sample["entry"] == ENTRY)
    feature = next(feature for feature in sample["features"] if feature["uid"] == FEATURE_UID)
    packet = SS.build_packet(sample, feature)
    curves = repository.curves(ENTRY)["curves"]
    default = evaluate_shoulder_significance(packet, curves)
    sensitivity = evaluate_sensitivity(sample, feature, repository)
    references = evaluate_reference_controls(library, repository)
    summary = {
        "schema": "chalcedony-opal-shoulder-audit/1.0",
        "rule_id": RULE_ID,
        "library_revision": library["version_control"]["revision"],
        "scientific_content_sha256": IR.content_sha256(library),
        "source_basis": repository.source_basis,
        "default_state": default["state"],
        "H_state": default["H_state"],
        "sensitivity_trajectories": sensitivity["trajectory_count"],
        "sensitivity_state_counts": sensitivity["state_counts"],
        "reference_controls": [
            {"entry": row["entry"], "status": row["status"], "depth": row["depth"]}
            for row in references
        ],
        "physical_absence_proven": False,
        "absolute_content_estimates": 0,
        "independent_phase_validation": False,
        "writeback_eligible_objects": 0,
        "main_library_modified": False,
        "boundary": "A weak or non-significant long-side shoulder indicates low opal content or unreliable detectability under current conditions, not physical absence.",
    }
    return {"evaluation": default, "sensitivity": sensitivity, "reference_controls": references, "summary": summary}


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
        (out / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
