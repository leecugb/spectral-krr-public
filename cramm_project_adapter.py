#!/usr/bin/env python3
"""Attach independent CRAMM rule-fit observations to official USGS records."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import cramm_rule_fit as CRF
import mechanism_audit as mechanism
import spectral_proposition_engine as SPE


def clean_pairs(raw):
    pairs = [
        (float(x), float(y)) for x, y in zip(raw["x"], raw["y"])
        if np.isfinite(x) and np.isfinite(y) and y > -1e30
    ]
    if len(pairs) < 10:
        raise ValueError("insufficient valid official samples")
    pairs.sort()
    return np.array([item[0] for item in pairs]), np.array([item[1] for item in pairs])


def run(entry, record, library_path, data_dir, usgs_dir, out_dir, fwhm_scales=None):
    library = json.loads(Path(library_path).read_text(encoding="utf-8"))
    sample = next(sample for sample in library["samples"] if sample["entry"] == entry)
    repository = SPE.OfficialRecordRepository(mechanism.CARD_DIR, usgs_dir)
    resolved = repository.curves(entry)
    curves = resolved["curves"]
    if record is None:
        record = next(iter(sorted(curves)))
    if record not in curves:
        raise ValueError(f"record not found for {entry}: {record}")
    x, y = clean_pairs(curves[record])
    bundle = CRF.load_bundle(data_dir)
    trajectories = []
    for scale in fwhm_scales or [1.0]:
        reference_map, resampling, fwhm = CRF.prepare_reference_map(bundle, x, fwhm_scale=scale)
        evaluation = CRF.evaluate_rule_set(y, x, bundle["rules"], reference_map)
        trajectories.append({
            "fwhm_scale": scale,
            "resampling": resampling,
            "estimated_fwhm": None if fwhm is None else fwhm.tolist(),
            "evaluation": evaluation,
        })
    selected = next((item for item in trajectories if item["fwhm_scale"] == 1.0), trajectories[0])
    result = selected["evaluation"]
    resampling = selected["resampling"]
    fwhm = selected["estimated_fwhm"]
    sensitivity = [
        {
            "fwhm_scale": item["fwhm_scale"],
            "candidate_count": item["evaluation"]["candidate_count"],
            "top_rule": item["evaluation"]["candidates"][0]["rule"] if item["evaluation"]["candidates"] else None,
            "top_five_rules": [candidate["rule"] for candidate in item["evaluation"]["candidates"][:5]],
        }
        for item in trajectories
    ]
    output = {
        "schema": "cramm-project-rule-fit/1.0",
        "entry": entry,
        "record": record,
        "sensor": curves[record]["sensor"],
        "library_revision": library["version_control"]["revision"],
        "official_record_provenance": resolved["record_provenance"][record],
        "resampling": resampling,
        "resampling_sensitivity": sensitivity,
        "fwhm_is_instrument_calibrated": False,
        "estimated_fwhm": fwhm,
        **result,
        "resampling_sensitivity": sensitivity,
        "boundary": "Rule-fit candidates on one official record. Not mineral identity, external accuracy or library writeback.",
    }
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=False)
    (out_dir / "rule_fit.json").write_text(json.dumps(output, ensure_ascii=False, indent=2, allow_nan=True) + "\n", encoding="utf-8")
    summary = {
        "schema": "cramm-project-rule-fit-summary/1.0",
        "entry": entry,
        "record": record,
        "candidate_count": result["candidate_count"],
        "rejected_count": result["rejected_count"],
        "unresolved_reference_count": result["unresolved_reference_count"],
        "top_candidates": [
            {"rule": item["rule"], "fit": item["fit"], "depth": item["depth"], "fd": item["fd"]}
            for item in result["candidates"][:10]
        ],
        "rejections": result["rejections"],
        "unresolved_references": result["unresolved_references"],
        "resampling": resampling,
        "resampling_sensitivity": sensitivity,
        "fwhm_is_instrument_calibrated": False,
        "mineral_attribution_accuracy_established": False,
        "main_library_modified": False,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--entry", required=True)
    parser.add_argument("--record")
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--usgs-dir", type=Path, default=ROOT / "usgs_splib07")
    parser.add_argument("--fwhm-scale", type=float, action="append")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.entry, args.record, args.library, args.data_dir, args.usgs_dir, args.out, args.fwhm_scale), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
