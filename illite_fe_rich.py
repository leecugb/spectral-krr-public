#!/usr/bin/env python3
"""Expert-given Fe-rich Illite IMt-1 mechanism model.

F006 is the 2.21 um parent/composite Al-OH band.  F003 is the 2.26 um Fe-OH
long-side shoulder nested in that parent.  F001/F002 are strong Fe2+ electronic
absorption candidates near 0.73/1.10 um.  The 0.56-to-0.35 um shortwave drop is
an edge, while the nearby reflectance peak is consistent with the expert-given
two-sided saturation model.  None of these observations alone establishes Fe
valence, site occupancy, saturation or composition in an unknown sample.
"""
import argparse
import collections
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))
import analyze as A
import inference_reproduction as IR
from card_audit.B033_geometry import edge_transition_geometry
import specialized_geometry as SG

ENTRY = "Illite IMt-1"
PARENT_UID = "F006"
SHOULDER_UID = "F003"
PEAK_UID = "F004"
FE2_UIDS = ("F001", "F002")
RULE_ID = "illite_imt1_fe_rich_model"
EXECUTION_TYPE = "illite_fe_oh_parent_shoulder_observation"
EVALUATION_METHOD = "stored_parent_nested_FeOH_shoulder_v1"
EDGE_INTERVAL_UM = (0.35, 0.56)


def expert_model():
    return {
        "H": "Fe_rich_illite_IMt1_expert_given",
        "F006": "2.21um_AlOH_parent_longward_of_Al_rich_reference",
        "F003": "2.26um_FeOH_long_side_shoulder_nested_in_F006",
        "F001": "strong_Fe2+_absorption_near_0.73um",
        "F002": "strong_Fe2+_absorption_near_1.10um_raw_CR_dual_track",
        "edge": "steep_drop_from_0.56um_toward_0.35um",
        "F004": "reflectance_peak_near_0.56um_expert_two_sided_saturation_candidate",
        "nesting_is_expected_not_duplicate_error": True,
        "single_feature_proves_Fe_rich": False,
        "saturation_proven_by_peak_alone": False,
        "writeback_eligible": False,
    }


def _feature(sample, uid):
    return next(feature for feature in sample["features"] if feature["uid"] == uid)


def _stored_band(feature, raw):
    x, y, input_qa = A.clean_with_qa(raw["x"], raw["y"])
    if len(x) < 5:
        raise ValueError("insufficient_contiguous_coverage")
    vector = feature["vector"]
    left, right = vector["full_left"], vector["full_right"]
    segment = A.contiguous_segment(input_qa, left, right)
    if segment is None:
        availability = "not_testable_no_spectrum_coverage" if x[0] > left or x[-1] < right else "not_testable_channel_gap" if input_qa.get("channel_gap_count") else "not_testable_contiguous_interval"
        raise ValueError(availability)
    points = [(a, b) for a, b in zip(x, y) if segment["left"] <= a <= segment["right"]]
    sx = [point[0] for point in points]
    sy = [point[1] for point in points]
    li = min(range(len(sx)), key=lambda index: abs(sx[index] - left))
    ri = min(range(len(sx)), key=lambda index: abs(sx[index] - right))
    if li >= ri:
        raise ValueError("insufficient_contiguous_coverage")
    result = A.band_geometry(sx, sy, li, ri)
    result["input_qa"] = input_qa
    result["contiguous_segment"] = segment
    return result


def evaluate_shoulder(sample, repository, center_tolerance=0.02, noise_multiplier=3.0, curves=None):
    parent = _feature(sample, PARENT_UID)
    shoulder = _feature(sample, SHOULDER_UID)
    if parent["source"]["record"] != shoulder["source"]["record"]:
        raise ValueError("IMt-1 parent and shoulder must use the same record")
    record = parent["source"]["record"]
    source_curves = curves if curves is not None else repository.curves(ENTRY)["curves"]
    raw = source_curves[record]
    try:
        parent_band = _stored_band(parent, raw)
        shoulder_band = _stored_band(shoulder, raw)
    except (KeyError, ValueError) as error:
        return {
            "state": "shoulder_unresolved_parent_or_component_geometry", "B_state": "shoulder_unresolved_parent_or_component_geometry",
            "H_state": "not_independently_evaluated", "records": [{
                "record": record, "sensor": parent["source"].get("sensor"), "measurement": raw.get("measurement"),
                "status": str(error), "record_state": "shoulder_unresolved_parent_or_component_geometry",
                "diagnostic_availability": str(error) if str(error).startswith("not_testable_") else "not_testable_contiguous_interval",
                "observation_qualified": False, "position_compatible": False,
            }],
            "physical_absence_proven": False, "mechanism_evaluated": False, "writeback_eligible": False,
        }
    x, y, input_qa = A.clean_with_qa(raw["x"], raw["y"])
    sigma = A.noise_sigma(y)
    median = abs(sorted(y)[len(y) // 2]) or 1.0
    depth_floor = max(0.003, noise_multiplier * sigma / median)
    parent_position = abs(parent_band["band_pos"] - parent["wavelength"]) <= center_tolerance
    shoulder_position = abs(shoulder_band["band_pos"] - shoulder["wavelength"]) <= center_tolerance
    nested = (
        shoulder_band["full_left"] >= parent_band["full_left"]
        and shoulder_band["full_right"] <= parent_band["full_right"]
    )
    long_side = shoulder_band["band_pos"] > parent_band["band_pos"]
    parent_qualified = not parent_band["cr_at_endpoint"] and parent_position
    geometry_qualified = (
        parent_qualified and nested and long_side and shoulder_position
        and not shoulder_band["cr_at_endpoint"]
    )
    raw_endpoint_limited = bool(shoulder_band["raw_at_endpoint"])
    depth_significant = parent_band["depth"] >= depth_floor and shoulder_band["depth"] >= depth_floor
    observation_qualified = geometry_qualified and depth_significant
    state = (
        "shoulder_not_significant_below_threshold" if geometry_qualified and not depth_significant
        else "shoulder_CR_structure_present_raw_endpoint_limited" if observation_qualified and raw_endpoint_limited
        else "shoulder_detected_candidate" if observation_qualified
        else "shoulder_unresolved_parent_or_component_geometry"
    )
    return {
        "state": state,
        "B_state": state,
        "H_state": "not_independently_evaluated",
        "expert_H": "FeOH_long_side_shoulder_of_Fe_rich_illite_parent",
        "records": [{
            "record": record,
            "sensor": parent["source"]["sensor"],
            "measurement": raw.get("measurement"), "input_qa": input_qa,
            "status": state,
            "record_state": state,
            "observation_qualified": observation_qualified,
            "position_compatible": parent_position and shoulder_position and long_side,
            "parent_uid": PARENT_UID,
            "parent_CR_center_um": parent_band["band_pos"],
            "parent_raw_center_um": parent_band["raw_band_pos"],
            "parent_endpoints_um": [parent_band["full_left"], parent_band["full_right"]],
            "parent_depth": parent_band["depth"],
            "parent_qualified": parent_qualified,
            "candidate": {
                "uid": SHOULDER_UID,
                "declared_center_um": shoulder["wavelength"],
                "CR_center_um": shoulder_band["band_pos"],
                "raw_center_um": shoulder_band["raw_band_pos"],
                "endpoints_um": [shoulder_band["full_left"], shoulder_band["full_right"]],
                "depth": shoulder_band["depth"],
                "depth_floor": depth_floor, "depth_significant": depth_significant,
                "CR_at_endpoint": shoulder_band["cr_at_endpoint"],
                "raw_at_endpoint": shoulder_band["raw_at_endpoint"],
                "raw_endpoint_limited": raw_endpoint_limited,
                "nested_inside_parent": nested,
                "long_side_of_parent": long_side,
                "geometry_qualified": geometry_qualified,
                "shoulder_shape_uniquely_proves_FeOH": False,
            },
        }],
        "expert_model": expert_model(),
        "nested_overlap_is_expected": True,
        "parent_band_absence_implied": False,
        "FeOH_content_estimate": None,
        "Fe_valence_or_site_occupancy_proven": False,
        "saturation_proven": False,
        "independent_external_validation": False,
        "noise_multiplier": noise_multiplier,
        "depth_floor": depth_floor,
        "physical_absence_proven": False,
        "mechanism_evaluated": False,
        "center_tolerance_um": center_tolerance,
        "writeback_eligible": False,
    }


def evaluate_sensitivity(sample, repository):
    """Probe automatic local windows without replacing the stored parent fingerprint."""
    parent = _feature(sample, PARENT_UID)
    shoulder = _feature(sample, SHOULDER_UID)
    record = parent["source"]["record"]
    raw = repository.curves(ENTRY)["curves"][record]
    x, y, input_qa = A.clean_with_qa(raw["x"], raw["y"])
    sigma = A.noise_sigma(y)
    median = sorted(y)[len(y) // 2] or 1.0
    trajectories = []
    for noise in (2.0, 3.0, 4.0):
        floor = max(0.003, noise * sigma / median)
        for tolerance in (0.01, 0.02, 0.03):
            parent_band = SG.anchored_contiguous(x, y, input_qa, parent["wavelength"], floor, center_tolerance=tolerance)
            for half_window in (0.015, 0.025, 0.04, 0.05):
                candidate = SG.anchored_contiguous(
                    x, y, input_qa, shoulder["wavelength"], floor,
                    half_window=half_window, center_tolerance=tolerance,
                )
                parent_ok = parent_band["status"] == "ok" and parent_band["position_compatible"]
                center_valid = SG.finite_center(candidate.get("center")) and SG.finite_center(parent_band.get("center"))
                long_side = candidate["center"] > parent_band["center"] if center_valid else False
                leakage = abs(candidate["center"] - parent_band["center"]) <= tolerance if center_valid else False
                geometry_ok = (
                    parent_ok and long_side and not leakage
                    and candidate["position_compatible"]
                    and candidate["geometry_status_before_noise"] == "ok"
                )
                state = (
                    "shoulder_unresolved_parent_leakage" if leakage
                    else "shoulder_unresolved_geometry_or_position" if not geometry_ok
                    else "shoulder_not_significant_below_threshold" if candidate["status"] == "noise_level"
                    else "shoulder_CR_structure_present_raw_endpoint_limited" if candidate.get("raw_at_endpoint")
                    else "shoulder_detected_candidate"
                )
                trajectories.append({
                    "state": state,
                    "B_state": state,
                    "H_state": "not_independently_evaluated",
                    "noise_multiplier": noise,
                    "center_tolerance_um": tolerance,
                    "half_window_um": half_window,
                    "parent_CR_center_um": parent_band["center"],
                    "candidate_CR_center_um": candidate["center"],
                    "candidate_raw_center_um": candidate["raw_band_pos"],
                    "candidate_depth": candidate["depth"],
                    "depth_floor": floor,
                    "raw_at_endpoint": candidate.get("raw_at_endpoint"),
                    "stored_parent_fingerprint_replaced": False,
                    "writeback_eligible": False,
                })
    return {
        "schema": "illite-imt1-FeOH-shoulder-sensitivity/1.0",
        "trajectory_count": len(trajectories),
        "trajectories": trajectories,
        "state_counts": dict(sorted(collections.Counter(row["state"] for row in trajectories).items())),
        "majority_vote_is_truth": False,
        "writeback_eligible": False,
    }


def evaluate_edges(sample, repository):
    rows = []
    for record, raw in sorted(repository.curves(ENTRY)["curves"].items()):
        x, y, input_qa = A.clean_with_qa(raw["x"], raw["y"])
        if not x or x[0] > EDGE_INTERVAL_UM[0] or x[-1] < EDGE_INTERVAL_UM[1]:
            rows.append({"record": record, "status": "no_spectrum_coverage"})
            continue
        segment = A.contiguous_segment(input_qa, *EDGE_INTERVAL_UM)
        if segment is None:
            rows.append({"record": record, "status": "not_testable_channel_gap", "diagnostic_availability": "not_testable_channel_gap", "input_qa": input_qa})
            continue
        points = [(a, b) for a, b in zip(x, y) if segment["left"] <= a <= segment["right"]]
        x = [point[0] for point in points]
        y = [point[1] for point in points]
        try:
            result = edge_transition_geometry(x, y, 0.56, *EDGE_INTERVAL_UM)
            direction_ok = result["delta"] > 0 and result.get("platform_direction_consistent_with_dominant_slope", True)
            rows.append({
                "record": record,
                "status": "edge_behavior_observed" if direction_ok else "edge_direction_review",
                **result,
                "shortwave_drop_toward_0.35um": direction_ok,
                "outside_plateau_assumption_validated": False,
                "right_side_contains_declining_Fe2_flank": True,
                "saturation_proven": False,
            })
        except ValueError as error:
            rows.append({"record": record, "status": "edge_geometry_unresolved", "reason": str(error)})
    return {
        "schema": "illite-imt1-edge-candidates/1.0",
        "records": rows,
        "execution_type": "edge_observation",
        "ordinary_band_depth_allowed": False,
        "saturation_proven_by_edge_or_peak": False,
        "writeback_eligible": False,
    }


def evaluate_case(library, repository):
    import spectral_proposition_engine as SPE
    sample = next(sample for sample in library["samples"] if sample["entry"] == ENTRY)
    default = evaluate_shoulder(sample, repository)
    sensitivity = evaluate_sensitivity(sample, repository)
    edges = evaluate_edges(sample, repository)
    peak = SPE.evaluate_feature(sample, _feature(sample, PEAK_UID), repository)
    Fe2 = [SPE.evaluate_feature(sample, _feature(sample, uid), repository) for uid in FE2_UIDS]
    summary = {
        "schema": "illite-imt1-fe-rich-model/1.0",
        "rule_id": RULE_ID,
        "library_revision": library["version_control"]["revision"],
        "scientific_content_sha256": IR.content_sha256(library),
        "default_shoulder_state": default["state"],
        "parent_uid": PARENT_UID,
        "shoulder_uid": SHOULDER_UID,
        "nested_overlap_is_expected": True,
        "sensitivity_trajectories": sensitivity["trajectory_count"],
        "sensitivity_state_counts": sensitivity["state_counts"],
        "edge_records_with_observed_behavior": sum(row["status"] == "edge_behavior_observed" for row in edges["records"]),
        "peak_state": peak["evaluation"]["state"],
        "Fe2_band_states": {uid: row["evaluation"]["state"] for uid, row in zip(FE2_UIDS, Fe2)},
        "expert_mechanism_model_supplied": True,
        "Fe_valence_or_site_occupancy_independently_proven": False,
        "saturation_independently_proven": False,
        "absolute_composition_estimates": 0,
        "independent_external_validation": False,
        "writeback_eligible_objects": 0,
        "main_library_modified": False,
        "boundary": "The expert model explains the sample; it is not a calibrated single-spectrum Fe-rich classifier or proof of Fe valence, Fe-OH abundance or saturation.",
    }
    return {
        "evaluation": default,
        "semantic_model": expert_model(),
        "sensitivity": sensitivity,
        "edges": edges,
        "peak": peak,
        "Fe2_bands": Fe2,
        "summary": summary,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--cards-dir", type=Path, default=ROOT / "sample_parse_cards_20261022" / "sample_parse_cards")
    parser.add_argument("--usgs-dir", type=Path, default=ROOT / "usgs_splib07")
    parser.add_argument("--out", type=Path, required=True)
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
