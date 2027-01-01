#!/usr/bin/env python3
"""Controlled common-geometry replay for the synthetic alunite temperature series.

Temperature labels come from sample entries and expert sentences, not from an
independent validation set.  Na and K endmembers are never pooled.  Intersection
and union continuum windows are both retained as sensitivity choices; no absolute
temperature or attribution accuracy is estimated and no result is written back.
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
import alunite_reasoning as AR
import inference_reproduction as IR

TEMPERATURE_SERIES = {
    "Alunite GDS95 Na Syn (150C)": {"temperature_C": 150.0, "endmember": "Na"},
    "Alunite GDS96 K  Syn (250C)": {"temperature_C": 250.0, "endmember": "K"},
    "Alunite GDS97 K Syn (150C)": {"temperature_C": 150.0, "endmember": "K"},
    "Alunite RES-2 K Syn (450C) RES-2": {"temperature_C": 450.0, "endmember": "K"},
    "Alunite RES-3 Na Syn (450C)": {"temperature_C": 450.0, "endmember": "Na"},
    "Alunite RES-4 Na Syn (300C)": {"temperature_C": 300.0, "endmember": "Na"},
}
SERIES_TARGETS = (
    ("Na", "alunite_1.77", 1.765),
    ("Na", "SO3_OH_2.17_complex", 2.17),
    ("K", "alunite_1.77", 1.765),
    ("K", "SO3_OH_2.17_complex", 2.17),
)
RULE_ID = "alunite_synthetic_temperature_series"


def selected_features(library, endmember, key):
    samples = {sample["entry"]: sample for sample in library["samples"]}
    selected = []
    for entry, label in TEMPERATURE_SERIES.items():
        if label["endmember"] != endmember:
            continue
        matches = [
            feature for feature in AR.sample_features(samples[entry])
            if feature["band_key"] == key and feature["status"] == "ok" and feature["endpoints_um"]
        ]
        if len(matches) > 1:
            raise ValueError(f"non-unique temperature-series feature: {entry}, {key}")
        if matches:
            selected.append({"entry": entry, **label, "feature": matches[0]})
    return sorted(selected, key=lambda row: row["temperature_C"])


def common_window(rows, variant):
    endpoints = [row["feature"]["endpoints_um"] for row in rows]
    if not endpoints:
        return None
    if variant == "intersection":
        left, right = max(item[0] for item in endpoints), min(item[1] for item in endpoints)
    elif variant == "union":
        left, right = min(item[0] for item in endpoints), max(item[1] for item in endpoints)
    else:
        raise ValueError(f"unknown common-window variant: {variant}")
    return [left, right] if left < right else None


def fixed_interval_band(raw, left, right, target, noise_multiplier=3.0, center_tolerance=0.02):
    """Measure one band on a declared common interval using upper_hull_v1."""
    x, y = A.clean(raw["x"], raw["y"])
    points = [(a, b) for a, b in zip(x, y) if left <= a <= right]
    base = {"target_um": target, "endpoints_um": [left, right], "point_count": len(points)}
    if len(points) < 5:
        return dict(base, status="insufficient_coverage", geometry_qualified=False, signal_qualified=False)
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    continuum = A.upper_continuum(xs, ys)
    if any(not math.isfinite(value) or value <= 1e-12 for value in continuum):
        return dict(base, status="geometry_unresolved_nonpositive_continuum", geometry_qualified=False, signal_qualified=False)
    crs = [value / continuum[index] for index, value in enumerate(ys)]
    cr_index = min(range(len(crs)), key=lambda index: crs[index])
    raw_index = min(range(len(ys)), key=lambda index: ys[index])
    cr_center, raw_center = xs[cr_index], xs[raw_index]
    depth = 1.0 - crs[cr_index]
    sigma = A.noise_sigma(y)
    median = sorted(ys)[len(ys) // 2] or 1.0
    floor = max(0.003, noise_multiplier * sigma / median)
    position_compatible = abs(cr_center - target) <= center_tolerance and cr_index not in (0, len(crs) - 1)
    geometry_status = "ok" if position_compatible else "position_mismatch_review"
    geometry_qualified = position_compatible
    signal_qualified = geometry_qualified and depth >= floor
    status = "ok" if signal_qualified else "noise_level" if geometry_qualified else geometry_status
    return dict(
        base,
        status=status,
        depth=depth,
        CR_center_um=cr_center,
        raw_center_um=raw_center,
        noise_sigma=sigma,
        depth_floor=floor,
        noise_multiplier=noise_multiplier,
        center_tolerance_um=center_tolerance,
        position_compatible=position_compatible,
        geometry_qualified=geometry_qualified,
        signal_qualified=signal_qualified,
        continuum_method="upper_hull_v1",
        depth_definition="1-min(reflectance/upper_hull_continuum)",
        physical_absence_proven=False,
    )


def direction(rows):
    depths = [row["measurement"].get("depth") for row in rows]
    if any(value is None for value in depths):
        return "unresolved_missing_depth"
    if all(a < b for a, b in zip(depths, depths[1:])):
        return "increasing_with_temperature"
    if all(a <= b for a, b in zip(depths, depths[1:])) and any(a < b for a, b in zip(depths, depths[1:])):
        return "nondecreasing_with_temperature"
    if len(set(depths)) == 1:
        return "unchanged"
    return "nonmonotonic"


def evaluate_series(library, repository, endmember, key, target, window_variant, noise_multiplier, center_tolerance):
    rows = selected_features(library, endmember, key)
    identity = {"endmember": endmember, "band_key": key, "target_um": target}
    if len({row["temperature_C"] for row in rows}) < 3:
        return {
            **identity,
            "state": "series_unresolved_fewer_than_three_temperature_labels",
            "window_variant": window_variant,
            "noise_multiplier": noise_multiplier,
            "center_tolerance_um": center_tolerance,
            "temperature_label_count": len(rows),
            "entries": [row["entry"] for row in rows],
            "observed_direction": "unresolved_insufficient_temperature_labels",
            "observations": [],
        }
    window = common_window(rows, window_variant)
    if window is None:
        return {**identity, "state": "series_unresolved_common_window", "observations": []}
    observations = []
    for row in rows:
        feature = row["feature"]
        curves = repository.curves(row["entry"])["curves"]
        raw = curves[feature["record"]]
        measurement = fixed_interval_band(
            raw, window[0], window[1], target,
            noise_multiplier=noise_multiplier, center_tolerance=center_tolerance,
        )
        observations.append({
            "entry": row["entry"],
            "temperature_C": row["temperature_C"],
            "temperature_label_source": "sample_entry_and_expert_sentence_not_independent_holdout",
            "uid": feature["uid"],
            "record": feature["record"],
            "sensor": feature["sensor"],
            "measurement_type": feature["measurement"],
            "source_endpoints_um": feature["endpoints_um"],
            "measurement": measurement,
        })
    return {
        **identity,
        "state": "series_observation_available_for_review",
        "window_variant": window_variant,
        "common_window_um": window,
        "common_window_rule": "reviewed_endpoint_intersection" if window_variant == "intersection" else "reviewed_endpoint_union_full_record_coverage",
        "noise_multiplier": noise_multiplier,
        "center_tolerance_um": center_tolerance,
        "temperature_labels_C": [row["temperature_C"] for row in observations],
        "observed_direction": direction(observations),
        "depths": [row["measurement"].get("depth") for row in observations],
        "geometry_qualified_count": sum(row["measurement"]["geometry_qualified"] for row in observations),
        "signal_qualified_count": sum(row["measurement"]["signal_qualified"] for row in observations),
        "observations": observations,
        "temperature_prediction_performed": False,
        "independent_holdout_validation": False,
        "accuracy_estimated": False,
    }


def evaluate_library(library, repository):
    trajectories = [
        evaluate_series(library, repository, endmember, key, target, window, noise, tolerance)
        for endmember, key, target in SERIES_TARGETS
        for window in ("intersection", "union")
        for noise in (2.0, 3.0, 4.0)
        for tolerance in (0.01, 0.02, 0.03)
    ]
    series = []
    for endmember, key, target in SERIES_TARGETS:
        subset = [row for row in trajectories if row["endmember"] == endmember and row["band_key"] == key]
        directions = collections.Counter(row.get("observed_direction", row["state"]) for row in subset)
        available = [row for row in subset if row.get("state") == "series_observation_available_for_review"]
        observed_directions = {row["observed_direction"] for row in available}
        series.append({
            "endmember": endmember,
            "band_key": key,
            "target_um": target,
            "trajectory_count": len(subset),
            "available_trajectory_count": len(available),
            "direction_counts": dict(sorted(directions.items())),
            "stable_direction_within_grid": bool(available) and len(available) == len(subset) and len(observed_directions) == 1,
            "observed_direction_if_stable": next(iter(observed_directions)) if len(observed_directions) == 1 and len(available) == len(subset) else None,
            "temperature_prediction_performed": False,
            "independent_holdout_validation": False,
        })
    return {
        "series": series,
        "trajectories": trajectories,
        "summary": {
            "schema": "alunite-temperature-common-geometry/1.0",
            "rule_id": RULE_ID,
            "library_revision": library["version_control"]["revision"],
            "scientific_content_sha256": IR.content_sha256(library),
            "source_basis": repository.source_basis,
            "temperature_cards": len(TEMPERATURE_SERIES),
            "series_targets": len(SERIES_TARGETS),
            "trajectories": len(trajectories),
            "series_with_at_least_three_temperature_labels": sum(row["available_trajectory_count"] > 0 for row in series),
            "stable_direction_series": sum(row["stable_direction_within_grid"] for row in series),
            "unresolved_series_targets": sum(row["available_trajectory_count"] == 0 for row in series),
            "absolute_temperature_predictions": 0,
            "independent_holdout_validation": False,
            "mineral_attribution_accuracy_estimated": False,
            "writeback_eligible_objects": 0,
            "main_library_modified": False,
            "boundary": "Endmember-stratified execution controls on label-bearing cards. Monotonicity is an observation, not a temperature calibration or accuracy estimate.",
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--cards-dir", type=Path, default=ROOT / "sample_parse_cards_20261022" / "sample_parse_cards")
    parser.add_argument("--usgs-dir", type=Path, default=ROOT / "usgs_splib07")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    library = json.loads(args.library.read_text(encoding="utf-8"))
    import spectral_proposition_engine as SPE
    repository = SPE.OfficialRecordRepository(args.cards_dir, args.usgs_dir)
    result = evaluate_library(library, repository)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    for name, value in result.items():
        (out / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
