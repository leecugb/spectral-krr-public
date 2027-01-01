#!/usr/bin/env python3
"""Read-only alunite Na/K position and crystallization-temperature reasoning.

The expert corpus supplies two different knowledge relations: band positions
vary with Na/K content, and band depths may vary with formation temperature.
This module keeps label compositions, candidate calibrations, measured depth
comparisons and temperature hypotheses separate.  It never treats a band as an
absolute composition or temperature meter and never writes scientific results.
"""
import argparse
import json
import math
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
RULE_ID = "alunite_na_k_position_temperature_depth"
SERIES_ENTRIES = (
    "Alunite0.35K+.65Na CU91-217H",
    "Alunite0.66K+.34Na CU91-217A",
    "Alunite0.73K+.27Na CU91-217D",
)
INTERMEDIATE = "K-Alunite CU98-5C Intermd. Temp?"
HIGH_REFERENCE = "K-Alunite CU91-217G1 High Temp?"
CARD_FILES = {
    SERIES_ENTRIES[0]: "190_Alunite0.35K+.65Na_CU91-217H.html",
    SERIES_ENTRIES[1]: "191_Alunite0.66K+.34Na_CU91-217A.html",
    SERIES_ENTRIES[2]: "192_Alunite0.73K+.27Na_CU91-217D.html",
    HIGH_REFERENCE: "193_K-Alunite_CU91-217G1_High_Temp_.html",
    INTERMEDIATE: "194_K-Alunite_CU98-5C_Intermd._Temp_.html",
}
SUPPORTED_ENTRIES = tuple(CARD_FILES)
BAND_ALIASES = {
    "OH_1.45_region": (1.45,),
    "alunite_1.77": (1.765, 1.768),
    "SO3_OH_2.17_complex": (2.17,),
    "alunite_2.32": (2.32,),
}
LABEL_PATTERN = re.compile(r"Alunite(?P<k>\d*\.?\d+)K\+(?P<na>\d*\.?\d+)Na", re.I)


def first_value(*values):
    return next((value for value in values if value is not None), None)


def parse_label_composition(entry):
    """Read a composition label without presenting it as spectral inference."""
    match = LABEL_PATTERN.search(entry)
    if not match:
        return None
    k, na = float(match.group("k")), float(match.group("na"))
    if not math.isclose(k + na, 1.0, abs_tol=1e-9) or na <= 0:
        raise ValueError(f"invalid alunite composition label: {entry}")
    return {
        "K_fraction": k,
        "Na_fraction": na,
        "K_Na_ratio": k / na,
        "source": "entry_label_not_spectral_inference",
    }


def band_key(feature):
    if feature.get("feature_type") != "band":
        return None
    wavelength = feature.get("wavelength")
    if not isinstance(wavelength, (int, float)):
        return None
    candidates = [
        (abs(wavelength - alias), key)
        for key, aliases in BAND_ALIASES.items()
        for alias in aliases
    ]
    distance, key = min(candidates)
    return key if distance <= 0.01 else None


def feature_view(feature):
    vector = feature.get("vector") or {}
    source = feature.get("source") or {}
    left, right = vector.get("full_left"), vector.get("full_right")
    return {
        "uid": feature.get("uid"),
        "band_key": band_key(feature),
        "status": feature.get("status"),
        "declared_wavelength_um": feature.get("wavelength"),
        "CR_center_um": first_value(vector.get("cr_band_pos"), vector.get("band_pos")),
        "raw_center_um": vector.get("raw_band_pos"),
        "depth": first_value(vector.get("depth"), vector.get("cr_depth")),
        "width_um": vector.get("width"),
        "endpoints_um": [left, right] if left is not None and right is not None else None,
        "geometry_method": vector.get("method"),
        "continuum_method": vector.get("continuum_method") or "legacy_unspecified",
        "depth_definition": vector.get("depth_definition"),
        "record": source.get("record"),
        "sensor": source.get("sensor"),
        "measurement": source.get("measurement"),
        "sentence_ids": feature.get("sentence_ids") or [],
        "semantic": feature.get("semantic"),
    }


def sample_features(sample):
    """Retain every band; only matched diagnostic keys enter calibration or comparison."""
    return [
        feature_view(feature) for feature in sample.get("features") or []
        if feature.get("feature_type") == "band"
    ]


def linear_candidate(points):
    """Return an in-sample linear candidate, never an independently validated calibration."""
    if len(points) < 3:
        return None
    xs = [point["CR_center_um"] for point in points]
    ys = [point["K_fraction"] for point in points]
    if any(value is None for value in xs) or len(set(xs)) < 2:
        return None
    mean_x, mean_y = sum(xs) / len(xs), sum(ys) / len(ys)
    denominator = sum((value - mean_x) ** 2 for value in xs)
    if denominator <= 0:
        return None
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / denominator
    intercept = mean_y - slope * mean_x
    residuals = [y - (slope * x + intercept) for x, y in zip(xs, ys)]
    total = sum((y - mean_y) ** 2 for y in ys)
    r2 = 1.0 - sum(value * value for value in residuals) / total if total > 0 else None
    return {
        "model": "K_fraction_equals_slope_times_CR_center_plus_intercept",
        "slope_per_um": slope,
        "intercept": intercept,
        "in_sample_r2": r2,
        "in_sample_residuals": residuals,
        "status": "candidate_in_sample_only_not_independently_validated",
        "automatic_ratio_inference_enabled": False,
        "leave_one_out_validation_performed": False,
    }


def position_direction(points):
    ordered = sorted(points, key=lambda point: point["K_fraction"])
    centers = [point["CR_center_um"] for point in ordered]
    if len(points) < 2 or any(value is None for value in centers):
        return "unresolved"
    if all(a < b for a, b in zip(centers, centers[1:])):
        return "increasing_with_K_fraction"
    if all(a > b for a, b in zip(centers, centers[1:])):
        return "decreasing_with_K_fraction"
    if len(set(centers)) == 1:
        return "unchanged_within_record_precision"
    return "nonmonotonic"


def analyze_series(library):
    samples = {sample["entry"]: sample for sample in library["samples"]}
    rows = []
    for entry in SERIES_ENTRIES:
        composition = parse_label_composition(entry)
        rows.append({
            "entry": entry,
            "composition": composition,
            "features": sample_features(samples[entry]),
        })
    bands = []
    for key in BAND_ALIASES:
        points = []
        for row in rows:
            matches = [feature for feature in row["features"] if feature["band_key"] == key]
            if len(matches) != 1:
                continue
            feature = matches[0]
            points.append({
                "entry": row["entry"],
                "K_fraction": row["composition"]["K_fraction"],
                "Na_fraction": row["composition"]["Na_fraction"],
                "composition_source": row["composition"]["source"],
                **feature,
            })
        instrument_compatible = bool(points) and len({
            (point["sensor"], point["measurement"]) for point in points
        }) == 1
        ordered = sorted(points, key=lambda point: point["K_fraction"])
        grouped = {}
        for point in ordered:
            grouped.setdefault((point["sensor"], point["measurement"]), []).append(point)
        instrument_groups = []
        for (sensor, measurement), group in sorted(grouped.items()):
            group = sorted(group, key=lambda point: point["K_fraction"])
            instrument_groups.append({
                "sensor": sensor,
                "measurement": measurement,
                "point_count": len(group),
                "entries": [point["entry"] for point in group],
                "observed_direction": position_direction(group),
                "calibration_state": (
                    "candidate_series_only_not_independently_validated" if len(group) >= 3
                    else "observation_only_two_points_no_stable_calibration" if len(group) == 2
                    else "calibration_unresolved_single_point"
                ),
                "linear_candidate": linear_candidate(group),
            })
        max_group = max((group["point_count"] for group in instrument_groups), default=0)
        bands.append({
            "band_key": key,
            "point_count": len(points),
            "points": ordered,
            "instrument_compatible": instrument_compatible,
            "observed_direction": position_direction(ordered) if instrument_compatible else "unresolved_mixed_instruments",
            "instrument_groups": instrument_groups,
            "maximum_same_instrument_points": max_group,
            "calibration_state": "candidate_series_only" if max_group >= 3 else "calibration_unresolved_requires_same_instrument_series",
            "linear_candidate": linear_candidate(ordered) if instrument_compatible else None,
            "independent_validation": False,
            "extrapolation_allowed": False,
        })
    return {
        "schema": "alunite-position-series/1.0",
        "entries": list(SERIES_ENTRIES),
        "composition_domain_K_fraction": [0.35, 0.73],
        "composition_domain_status": "label_range_only_not_a_validated_calibration_domain",
        "bands": bands,
        "composition_labels_are_not_spectral_predictions": True,
        "calibration_is_not_independently_validated": True,
        "automatic_ratio_inference_enabled": False,
        "extrapolation_to_K_rich_endmembers_allowed": False,
    }


def compare_temperature(target_sample, reference_sample):
    """Compare matched card geometry while retaining temperature as a hypothesis."""
    target_features = sample_features(target_sample)
    reference_features = sample_features(reference_sample)
    comparisons = []
    for key in BAND_ALIASES:
        target_matches = [feature for feature in target_features if feature["band_key"] == key]
        reference_matches = [feature for feature in reference_features if feature["band_key"] == key]
        if len(target_matches) != 1 or len(reference_matches) != 1:
            continue
        target, reference = target_matches[0], reference_matches[0]
        instrument_compatible = (
            target["sensor"] == reference["sensor"]
            and target["measurement"] == reference["measurement"]
        )
        geometry_compatible = (
            target["geometry_method"] == reference["geometry_method"]
            and target["continuum_method"] == reference["continuum_method"]
            and target["endpoints_um"] == reference["endpoints_um"]
            and target["endpoints_um"] is not None
        )
        centers_compatible = (
            target["CR_center_um"] is not None and reference["CR_center_um"] is not None
            and abs(target["CR_center_um"] - reference["CR_center_um"]) <= 0.02
        )
        depths_available = target["depth"] is not None and reference["depth"] is not None
        usable = instrument_compatible and geometry_compatible and centers_compatible and depths_available
        ratio = target["depth"] / reference["depth"] if usable and reference["depth"] > 0 else None
        comparisons.append({
            "band_key": key,
            "target_uid": target["uid"],
            "reference_uid": reference["uid"],
            "target": target,
            "reference": reference,
            "instrument_compatible": instrument_compatible,
            "geometry_compatible": geometry_compatible,
            "position_compatible": centers_compatible,
            "depths_available": depths_available,
            "qualified_same_band_comparison": usable,
            "target_depth": target["depth"],
            "reference_depth": reference["depth"],
            "depth_ratio_target_over_reference": ratio,
            "relative_depth": (
                "lower" if usable and target["depth"] < reference["depth"]
                else "higher" if usable and target["depth"] > reference["depth"]
                else "equal" if usable else "unresolved"
            ),
        })
    qualified = [row for row in comparisons if row["qualified_same_band_comparison"]]
    directions = {row["relative_depth"] for row in qualified}
    if qualified and directions == {"lower"}:
        state = "relative_lower_crystallization_temperature_candidate_not_confirmed"
        direction = "lower_than_reference_candidate"
    elif qualified and directions == {"higher"}:
        state = "relative_higher_crystallization_temperature_candidate_not_confirmed"
        direction = "higher_than_reference_candidate"
    elif qualified:
        state = "temperature_unresolved_mixed_relative_depth_pattern"
        direction = "unresolved"
    else:
        state = "temperature_unresolved_no_qualified_matched_band"
        direction = "unresolved"
    return {
        "state": state,
        "relative_temperature_direction": direction,
        "reference_entry": reference_sample["entry"],
        "reference_card": CARD_FILES.get(reference_sample["entry"]),
        "comparisons": comparisons,
        "qualified_comparison_count": len(qualified),
        "comparison_basis": "reviewed_card_vectors_same_band_same_instrument_same_geometry",
        "source_modality": "tentative_may_indicate",
        "required_controls": {
            "matched_instrument_and_geometry": "satisfied" if qualified else "evidence_missing",
            "Al_deficiency": "evidence_missing",
            "Na_K_and_phase_composition": "evidence_missing",
            "grain_size_and_saturation": "evidence_missing",
            "independent_temperature_evidence": "evidence_missing",
        },
        "reference_condition": "G1_high_temperature_inference_is_conditional_on_Al_deficiency",
        "depth_is_not_integrated_intensity": True,
        "temperature_proven": False,
        "absolute_temperature_estimate": None,
        "independent_temperature_validation": False,
    }


def evaluate_entry(library, entry):
    if entry not in SUPPORTED_ENTRIES:
        raise ValueError(f"unsupported alunite reasoning entry: {entry}")
    samples = {sample["entry"]: sample for sample in library["samples"]}
    sample = samples[entry]
    series = analyze_series(library)
    label = parse_label_composition(entry)
    if label:
        composition = {
            "state": "label_composition_known_position_series_candidate_not_independently_validated",
            "label_composition": label,
            "spectral_ratio_inferred": False,
            "spectral_ratio_estimate": None,
            "series": series,
            "boundary": "The entry label supplies composition. Series positions are candidate calibration evidence, not an independent spectral recovery of that ratio.",
        }
    else:
        composition = {
            "state": "composition_unresolved_validated_calibration_and_interpolation_domain_required",
            "label_composition": None,
            "spectral_ratio_inferred": False,
            "spectral_ratio_estimate": None,
            "calibration_domain_K_fraction": series["composition_domain_K_fraction"],
            "extrapolation_allowed": False,
            "boundary": "No exact K/Na ratio is inferred from a single band or by extrapolating beyond the three composition labels.",
        }
    if entry == INTERMEDIATE:
        temperature = compare_temperature(sample, samples[HIGH_REFERENCE])
    elif entry == HIGH_REFERENCE:
        temperature = {
            "state": "relative_high_crystallization_temperature_candidate_conditional_on_Al_deficiency",
            "relative_temperature_direction": "higher_than_intermediate_candidate",
            "reference_entry": INTERMEDIATE,
            "reference_card": CARD_FILES[INTERMEDIATE],
            "comparisons": [],
            "qualified_comparison_count": 0,
            "required_controls": {
                "Al_deficiency": "evidence_missing",
                "independent_temperature_evidence": "evidence_missing",
            },
            "temperature_proven": False,
            "absolute_temperature_estimate": None,
            "independent_temperature_validation": False,
        }
    else:
        temperature = {
            "state": "temperature_unresolved_reference_sample_and_controls_required",
            "relative_temperature_direction": "unresolved",
            "comparisons": [],
            "qualified_comparison_count": 0,
            "temperature_proven": False,
            "absolute_temperature_estimate": None,
            "independent_temperature_validation": False,
        }
    return {
        "schema": "alunite-composition-temperature-reasoning/1.0",
        "ok": True,
        "applicable": True,
        "rule_id": RULE_ID,
        "entry": entry,
        "card_file": CARD_FILES[entry],
        "source_sentences": sample.get("sentences") or [],
        "features": sample_features(sample),
        "composition": composition,
        "temperature": temperature,
        "H_state": "not_independently_evaluated",
        "confidence": "not_assessed",
        "writeback_eligible": False,
        "main_library_modified": False,
        "boundary": "Candidate typed reasoning only. Band position does not uniquely determine composition and band depth does not directly measure crystallization temperature.",
    }


def evaluate_library(library):
    cards = [evaluate_entry(library, entry) for entry in SUPPORTED_ENTRIES]
    intermediate = next(card for card in cards if card["entry"] == INTERMEDIATE)
    return {
        "cards": cards,
        "summary": {
            "schema": "alunite-reasoning-summary/1.0",
            "library_revision": library["version_control"]["revision"],
            "rule_id": RULE_ID,
            "cards_evaluated": len(cards),
            "composition_series_cards": len(SERIES_ENTRIES),
            "spectral_ratio_inferences": 0,
            "absolute_temperature_estimates": 0,
            "qualified_temperature_depth_comparisons": intermediate["temperature"]["qualified_comparison_count"],
            "intermediate_temperature_state": intermediate["temperature"]["state"],
            "H_not_independently_evaluated": len(cards),
            "writeback_eligible_objects": 0,
            "main_library_modified": False,
            "boundary": "Execution controls on five cards. Label compositions and tentative source statements are not independent calibration or temperature validation.",
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    library = json.loads(args.library.read_text(encoding="utf-8"))
    result = evaluate_library(library)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    for card in result["cards"]:
        filename = card["card_file"].replace(".html", ".json")
        (out / filename).write_text(json.dumps(card, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (out / "summary.json").write_text(json.dumps(result["summary"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
