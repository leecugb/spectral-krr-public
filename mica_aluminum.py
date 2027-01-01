#!/usr/bin/env python3
"""White-mica octahedral-Al versus Al-OH band-position reasoning.

The expert rule is directional: higher octahedral Al corresponds to a shorter
Al-OH combination-band wavelength.  The corpus cites Swayze et al. (2014),
Figure 9 for quantitative determination, but that equation is not transcribed
here.  This module therefore evaluates ordinal direction only and never emits
an absolute Al estimate.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))
import analyze as A
import inference_reproduction as IR

RULE_ID = "mica_octahedral_Al_band_position"
IMT1_ENTRY = "Illite IMt-1"
IMT1_UID = "F006"

SERIES = (
    {"entry": "MedHi Al-muscovite +others CU91-252D", "uid": "F003", "Al_ordinal": 3, "label": "medhi_Al"},
    {"entry": "Medlow Al-muscovite CU91-250A", "uid": "F004", "Al_ordinal": 2, "label": "medlow_Al"},
    {"entry": "Muscovite CU98-8H low-Al + quartz", "uid": "F003", "Al_ordinal": 1, "label": "low_Al"},
)
REFERENCES = (
    {"entry": "Chlorite+Muscovite CU93-65A", "uid": "F001", "Al_ordinal": 3, "label": "Al_rich_reference"},
    {"entry": "Illite CU00-5B Hi-Al+Quartz", "uid": "F002", "Al_ordinal": 3, "label": "Hi_Al_illite_or_muscovite_reference"},
)
SCOPES = {item["entry"]: item for item in SERIES + REFERENCES + ({"entry": IMT1_ENTRY, "uid": IMT1_UID, "label": "Fe_rich_illite_expert_model"},)}


def scope(sample, feature):
    item = SCOPES.get(sample["entry"])
    return item if item and item["uid"] == feature.get("uid") else None


def _feature(library, entry, uid):
    sample = next(sample for sample in library["samples"] if sample["entry"] == entry)
    return sample, next(feature for feature in sample["features"] if feature["uid"] == uid)


def _replay(feature, repository):
    raw = repository.curves(feature["entry"])["curves"][feature["source"]["record"]]
    x, y = A.clean(raw["x"], raw["y"])
    vector = feature.get("vector") or {}
    left, right = vector.get("full_left"), vector.get("full_right")
    if left is None or right is None:
        return {"status": "stored_interval_missing"}
    li = min(range(len(x)), key=lambda index: abs(x[index] - left))
    ri = min(range(len(x)), key=lambda index: abs(x[index] - right))
    result = A.band_geometry(x, y, li, ri)
    return {
        "status": "ok" if not result["cr_at_endpoint"] else "geometry_unresolved",
        "declared_center_um": feature["wavelength"],
        "CR_center_um": result["band_pos"],
        "raw_center_um": result["raw_band_pos"],
        "endpoints_um": [result["full_left"], result["full_right"]],
        "depth": result["depth"],
        "record": feature["source"]["record"],
        "sensor": feature["source"]["sensor"],
        "measurement": feature["source"]["measurement"],
        "cross_instrument_depth_comparison_allowed": False,
    }


def evaluate_case(library, repository):
    rows = []
    for item in SERIES + REFERENCES:
        sample, feature = _feature(library, item["entry"], item["uid"])
        rows.append({**item, **_replay(feature, repository)})
    series = sorted(rows[:len(SERIES)], key=lambda row: row["Al_ordinal"], reverse=True)
    pairs = []
    for index, higher in enumerate(series):
        for lower in series[index + 1:]:
            consistent = higher["CR_center_um"] < lower["CR_center_um"]
            pairs.append({
                "higher_Al_entry": higher["entry"],
                "lower_Al_entry": lower["entry"],
                "higher_Al_CR_center_um": higher["CR_center_um"],
                "lower_Al_CR_center_um": lower["CR_center_um"],
                "negative_direction_consistent": consistent,
            })
    sample, feature = _feature(library, IMT1_ENTRY, IMT1_UID)
    imt1 = _replay(feature, repository)
    result = {
        "series": series,
        "reference_rows": rows[len(SERIES):],
        "pairwise_direction_checks": pairs,
        "IMt1": {
            **imt1,
            "interpretation": "expert_given_Fe_Mg_substitution_lower_relative_octahedral_Al_longward_shift_candidate",
            "included_in_ordinal_calibration": False,
            "absolute_Al_estimate": None,
            "extrapolation_allowed": False,
        },
        "Al_variable": "octahedral_Al_not_bulk_Al2O3",
        "equation_source": "Swayze et al. 2014 Figure 9 as cited by MedHi Al-muscovite CU91-252D S05",
        "equation_status": "referenced_not_transcribed_or_validated_here",
        "absolute_Al_estimates": 0,
        "writeback_eligible": False,
    }
    summary = {
        "schema": "mica-octahedral-Al-band-position/1.0",
        "rule_id": RULE_ID,
        "library_revision": library["version_control"]["revision"],
        "scientific_content_sha256": IR.content_sha256(library),
        "ordinal_pairwise_checks": len(pairs),
        "negative_direction_consistent_checks": sum(row["negative_direction_consistent"] for row in pairs),
        "ordinal_labels_are_quantitative_Al_measurements": False,
        "IMt1_CR_center_um": imt1["CR_center_um"],
        "IMt1_in_calibration": False,
        "absolute_Al_estimates": 0,
        "independent_external_validation": False,
        "writeback_eligible_objects": 0,
        "main_library_modified": False,
        "boundary": "Directional expert rule only. No Swayze equation, absolute Al content, universal threshold or single-band Fe-rich proof is generated.",
    }
    return {"evaluation": result, "summary": summary}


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
