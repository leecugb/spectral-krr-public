#!/usr/bin/env python3
"""Fixed-interval alunite analysis using user-declared continuum endpoints.

Intervals are exact endpoints, not aliases for the shared hull/parabola model.
Linear continuum removal uses interpolated reflectance at the exact endpoints;
raw and CR positions, depth, noise and QC remain separate candidate observations.
"""
import argparse
import collections
import csv
import json
import math
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))
import analyze as A
import reasoning_run_manifest as RRM
import spectral_skill_integration as S
import alunite_usgs_modeling as AM
import alunite_measured_na as MN

SCHEMA = "alunite-fixed-endpoint-analysis/1.0"
INTERVALS = {
    "OH_1.47": (1.4550, 1.5117),
    "alunite_1.77": (1.68975, 1.81137),
    "alunite_2.32": (2.29185, 2.35751),
}
COMPOSITION_450 = (("RES-2", 0.0), ("RES10", 0.56), ("RES12", 0.78), ("RES-3", 1.0))
TEMPERATURE = {
    "Na": (("GDS95", 150.0), ("RES-4", 300.0), ("RES-3", 450.0)),
    "K": (("GDS97", 150.0), ("GDS96", 250.0), ("RES-2", 450.0)),
}


def vertex(x, y, index):
    """Three-point parabola, accepted only if its vertex stays in the interval."""
    if index <= 0 or index >= len(x) - 1:
        return None
    x0, x1, x2 = x[index - 1:index + 2]
    y0, y1, y2 = y[index - 1:index + 2]
    d1 = (y1 - y0) / (x1 - x0)
    d2 = (y2 - y1) / (x2 - x1)
    a = (d2 - d1) / (x2 - x0)
    if a == 0:
        return None
    b = d1 - a * (x0 + x1)
    position = -b / (2 * a)
    return position if x[0] < position < x[-1] else None


def interval_measurement(record, lib, key):
    left, right = INTERVALS[key]
    spectrum = lib.load(record)
    x, y = A.clean(list(spectrum.wavelength), list(spectrum.reflectance))
    base = {
        "band_key": key, "interval_um": [left, right],
        "continuum_method": "linear_endpoint_exact_interpolation",
        "window_um": [left, right], "valid_um": [left, right],
        "method": "fixed_interval_linear_endpoint_ratio_v1",
        "raw_state": "raw_not_evaluated",
        "raw_center_nm": None, "absorption_wavelength_nm": None,
        "absorption_wavelength_source": "raw_minimum_with_one_neighbor_each_side_parabola",
        "raw_discrete_nm": None, "CR_center_nm": None, "CR_depth": None,
        "physical_absence_proven": False,
    }
    if not x or x[0] > left or x[-1] < right:
        return dict(base, state="insufficient_spectrum_coverage",
                    raw_reliable=False, raw_edge_pinned=False,
                    reliable=False, edge_pinned=False, signal_qualified=False)
    inside = [(a, b) for a, b in zip(x, y) if left < a < right]
    if len(inside) < 3:
        return dict(base, state="insufficient_interval_points", point_count=len(inside),
                    raw_reliable=False, raw_edge_pinned=False,
                    reliable=False, edge_pinned=False, signal_qualified=False)
    # Exact continuum endpoints are interpolated, not moved to the nearest channel.
    x_full = [left] + [point[0] for point in inside] + [right]
    y_full = [float(np.interp(left, x, y))] + [point[1] for point in inside] + [float(np.interp(right, x, y))]
    if y_full[0] <= 0 or y_full[-1] <= 0:
        return dict(base, state="nonpositive_continuum_endpoint",
                    raw_reliable=False, raw_edge_pinned=False,
                    reliable=False, edge_pinned=False, signal_qualified=False)
    continuum = [y_full[0] + (y_full[-1] - y_full[0]) * (value - left) / (right - left)
                 for value in x_full]
    if any(not math.isfinite(value) or value <= 0 for value in continuum):
        return dict(base, state="nonpositive_continuum",
                    raw_reliable=False, raw_edge_pinned=False,
                    reliable=False, edge_pinned=False, signal_qualified=False)
    crs = [value / continuum[index] for index, value in enumerate(y_full)]
    cr_index = min(range(len(crs)), key=lambda index: crs[index])
    raw_index = min(range(len(y_full)), key=lambda index: y_full[index])
    cr_discrete = x_full[cr_index]
    raw_discrete = x_full[raw_index]
    cr_center = vertex(x_full, crs, cr_index)
    raw_center = vertex(x_full, y_full, raw_index)
    sampling = float(np.median(np.diff(x_full))) if len(x_full) > 1 else None
    depth = 1.0 - crs[cr_index]
    sigma = A.noise_sigma(y_full)
    median = float(np.median(y_full)) or 1.0
    floor = max(0.003, 3.0 * sigma / median)
    cr_edge = cr_index in (0, len(crs) - 1) or (
        sampling is not None and min(cr_discrete - left, right - cr_discrete) < 2 * sampling
    )
    raw_edge = raw_index in (0, len(y_full) - 1) or (
        sampling is not None and min(raw_discrete - left, right - raw_discrete) < 2 * sampling
    )
    cr_correction = None if cr_center is None else cr_center - cr_discrete
    raw_correction = None if raw_center is None else raw_center - raw_discrete
    reliable = cr_center is not None and sampling is not None and abs(cr_correction or 0) < sampling and not cr_edge
    raw_reliable = raw_center is not None and sampling is not None and abs(raw_correction or 0) < sampling and not raw_edge
    return dict(
        base, state="ok" if reliable and raw_reliable else "partial_raw_review" if reliable else "edge_pinned_review" if cr_edge else "vertex_unavailable_review",
        raw_state="ok" if raw_reliable else "raw_edge_pinned_review" if raw_edge else "raw_vertex_unavailable_review",
        point_count=len(x_full), sampling_nm=sampling * 1000 if sampling is not None else None,
        continuum_left_reflectance=y_full[0], continuum_right_reflectance=y_full[-1],
        raw_center_nm=raw_center * 1000 if raw_center is not None else None,
        absorption_wavelength_nm=raw_center * 1000 if raw_center is not None else None,
        absorption_wavelength_source="raw_minimum_with_one_neighbor_each_side_parabola",
        raw_discrete_nm=raw_discrete * 1000,
        raw_correction_nm=raw_correction * 1000 if raw_correction is not None else None,
        raw_reliable=raw_reliable, raw_edge_pinned=raw_edge,
        CR_center_nm=cr_center * 1000 if cr_center is not None else None,
        CR_discrete_nm=cr_discrete * 1000,
        CR_correction_nm=cr_correction * 1000 if cr_correction is not None else None,
        CR_depth=depth, depth_floor_3sigma=floor, noise_sigma=sigma,
        reliable=reliable, edge_pinned=cr_edge,
        signal_qualified=reliable and depth >= floor,
        depth_definition="1-min(CR) at discrete minimum; center may use three-point vertex",
    )


def unique_record(lib, row):
    matches = [record for record in lib.records
               if record.sample_id == row["sample_id"] and record.sensor == row["sensor"]
               and record.quality == row["quality"] and record.mtype == row["mtype"]
               and record.name == row["name"]]
    if len(matches) != 1:
        raise ValueError("nonunique selected USGS record: %s" % row["name"])
    return matches[0]


def run(root, out):
    out = S.ensure_absent(out)
    adapter = S.LibraryAdapter("usgs", root)
    lib = adapter.lib
    inventory = AM.inventory(lib)
    measured = []
    for row in inventory:
        record = unique_record(lib, row)
        measured.append({**row, "measurements": {
            key: interval_measurement(record, lib, key) for key in INTERVALS
        }})
    by_id = {row["sample_id"]: row for row in measured}
    composition_rows = []
    for sample_id, fraction in COMPOSITION_450:
        row = by_id[sample_id]
        composition_rows.append({
            "sample_id": sample_id, "Na_label_fraction": fraction,
            "label_source": "synthetic_preparation_label_not_XRF_table",
            "temperature_C": 450.0, "measurements": row["measurements"],
        })
    models = []
    for key in INTERVALS:
        for parameter in ("raw_center_nm", "CR_center_nm", "CR_depth"):
            models.append(AM.candidate_model(
                "fixed_endpoint_Na_label_vs_%s_%s" % (key, parameter),
                composition_rows, parameter, key,
            ))
    measured_na_models = MN.build_models(measured)
    measured_na_summary = MN.evidence_summary(measured)
    temperature_rows = []
    for endmember, entries in TEMPERATURE.items():
        for key in INTERVALS:
            for parameter in ("raw_center_nm", "CR_center_nm", "CR_depth"):
                values = []
                qualified = []
                for sample_id, temp in entries:
                    measurement = by_id[sample_id]["measurements"][key]
                    value = AM.qualified_parameter(measurement, parameter)
                    values.append(value)
                    qualified.append(value is not None)
                temperature_rows.append({
                    "endmember": endmember, "band_key": key, "parameter": parameter,
                    "entries": [sample_id for sample_id, _ in entries],
                    "temperature_labels_C": [temp for _, temp in entries],
                    "values": values, "qualified_flags": qualified,
                    "qualified_count": sum(qualified),
                    "observed_direction": AM.direction(values),
                    "absolute_temperature_prediction": False,
                    "independent_temperature_validation": False,
                })
    grain = [row for row in measured if row["sensor"] == "ASDFR" and row["name"].startswith("Alunite_HS295")]
    summary = {
        "schema": SCHEMA, "records": len(measured),
        "name_groups": len({row["name"] for row in measured}),
        "measured_chemistry_table_records": sum(row["has_measured_chemistry_table"] for row in measured),
        "unique_measured_chemistry_tables": len({
            json.dumps(row["oxides"], sort_keys=True) for row in measured if row["has_measured_chemistry_table"]
        }),
        "mixture_or_phase_review_records": sum(row["mixture_or_phase_review_required"] for row in measured),
        "composition_conflict_records": sum(row["composition_note"]["possible_conflict"] for row in measured),
        "textual_measured_Na_records": measured_na_summary["records"],
        "textual_measured_Na_name_groups": measured_na_summary["name_groups"],
        "textual_measured_Na_specimen_groups": measured_na_summary["specimen_groups"],
        "preparation_label_candidate_models": len(models),
        "measured_Na_candidate_models": len(measured_na_models),
        "candidate_models": len(models) + len(measured_na_models),
        "identifiable_models": sum(row.get("fit", {}).get("state") == "identified" for row in models + measured_na_models),
        "temperature_tracks": len(temperature_rows),
        "absolute_temperature_predictions": 0,
        "independent_external_validation": False,
        "scientific_status": "candidate_not_promoted",
        "writeback_eligible": False, "main_library_modified": False,
        "intervals": INTERVALS,
        "boundary": "Exact-endpoint linear-continuum candidate analysis only; textual measured Na/K, preparation labels and temperature relationships remain separate and require independent validation.",
    }
    output = {
        "summary": summary, "fixed_endpoint_measurements": measured,
        "composition_candidates": models,
        "measured_composition_evidence": MN.evidence_rows(measured),
        "measured_composition_candidates": measured_na_models,
        "temperature_observations": temperature_rows,
        "HS295_grain_sensitivity": grain,
    }
    directory = S.create_output(out)
    for name, value in output.items():
        S.write_json(directory / (name + ".json"), value)
    with (directory / "inventory.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "name", "sample_id", "sensor", "quality", "mtype", "file",
            "analysis_type", "has_measured_chemistry_table", "label_Na_fraction",
            "measured_Na_fraction", "Na_measurement_method", "Na_evidence_scope", "specimen_group",
            "mixture_or_phase_review_required", "record_sha256", "metadata_sha256",
        ])
        writer.writeheader()
        for row in measured:
            evidence = row["measured_composition"]
            values = {key: row[key] for key in writer.fieldnames if key in row}
            values.update({
                "measured_Na_fraction": evidence["measured_Na_fraction"],
                "Na_measurement_method": evidence["measurement_method"],
                "Na_evidence_scope": evidence["evidence_scope"],
                "specimen_group": evidence["specimen_group"],
            })
            writer.writerow(values)
    lines = [
        "# Alunite fixed-endpoint linear-continuum candidate analysis", "",
        "使用用户指定的三个区间及精确端点插值。所有关系均为候选，未写回主库。", "",
        "区间：1.4550–1.5117 / 1.68975–1.81137 / 2.29185–2.35751 µm。", "",
        "记录：%d；候选模型：%d；绝对温度预测：0；独立外部验证：false。" % (len(measured), len(models) + len(measured_na_models)), "",
        "文本型实测 Na：%d 条记录、%d 个名称、%d 个标本组；与合成制备标签模型分开。" % (measured_na_summary["records"], measured_na_summary["name_groups"], measured_na_summary["specimen_groups"]), "",
        "共享化学证据和重复光谱不作为独立化学测量；多相 bulk 组成不提升为纯端元。", "",
    ]
    S.write_text(directory / "README.md", "\n".join(lines))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--usgs-root", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    result = run(args.usgs_root, args.out)
    print(json.dumps(S.jsonable(result), ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
