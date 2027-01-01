#!/usr/bin/env python3
"""USGS-only alunite spectral-parameter / composition candidate modeling.

Three evidence classes are kept separate: measured chemistry tables, synthetic
preparation labels and natural/multiphase archive descriptions.  All models are
candidates and never write to the main library.
"""
import argparse
import collections
import csv
import json
import math
import re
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
from spectral_modeling.validation import bootstrap_ci, fit_ols, loo_evaluation
import alunite_measured_na as MN

SCHEMA = "alunite-usgs-modeling/1.0"
PROTOCOLS = {
    "alunite_1.77": {"window": (1.66, 1.83), "valid": (1.75, 1.78)},
    "SO3_OH_2.17_complex": {"window": (2.08, 2.27), "valid": (2.15, 2.19)},
    "alunite_2.32": {"window": (2.27, 2.38), "valid": (2.30, 2.34)},
}
COMPOSITION_450 = (
    ("RES-2", 0.0, "K_syn_450C"),
    ("RES10", 0.56, "Na56_syn_450C"),
    ("RES12", 0.78, "Na78_syn_450C"),
    ("RES-3", 1.0, "Na_syn_450C"),
)
TEMPERATURE = {
    "Na": (("GDS95", 150.0), ("RES-4", 300.0), ("RES-3", 450.0)),
    "K": (("GDS97", 150.0), ("GDS96", 250.0), ("RES-2", 450.0)),
}
MIXTURE_MARKERS = ("+", "two alunite phases", "kaolinite", "quartz", "dickite", "pyrophyl", "jaro")


def clean_text(text):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()


def section(text, key, length=9000):
    start = text.find(key)
    return clean_text(text[start:start + length]) if start >= 0 else ""


def label_composition(name):
    """Return only explicit preparation/name labels, never a chemical measurement."""
    match = re.search(r"Alunite(?P<k>\d*\.\d+)K\+(?P<na>\d*\.\d+)Na", name, re.I)
    if match:
        k, na = float(match.group("k")), float(match.group("na"))
        if math.isclose(k + na, 1.0, abs_tol=1e-9):
            return na
    match = re.search(r"NA(\d+(?:\.\d+)?)%", name, re.I)
    if match:
        return float(match.group(1)) / 100.0
    if re.search(r"Na[_ ]Syn", name, re.I):
        return 1.0
    if re.search(r"K[_ ]Syn", name, re.I):
        return 0.0
    match = re.search(r"Alunite_(?:GDS\d+|AL\d+)_(?:Na)(\d+)(?:\b|_)", name, re.I)
    if match:
        return float(match.group(1)) / 100.0
    return None


def composition_note(name, html):
    text = section(html, "COMPOSITION_DISCUSSION:")
    match = re.search(r"(\d*\.\d+)\s*X\s*Na", text, re.I)
    label = label_composition(name)
    if match and label is not None:
        archive = float(match.group(1))
        return {"archive_text_XNa": archive, "label_Na_fraction": label,
                "possible_conflict": not math.isclose(archive, label, abs_tol=0.005),
                "text": text[:1500]}
    return {"archive_text_XNa": None, "label_Na_fraction": label,
            "possible_conflict": False, "text": text[:1500]}


def half_depth_width(x, cr, valid):
    """CR half-depth width around the valid-domain minimum."""
    x = np.asarray(x, dtype=float)
    cr = np.asarray(cr, dtype=float)
    mask = (x > valid[0]) & (x < valid[1])
    if not mask.any():
        return None
    local = np.flatnonzero(mask)[int(np.argmin(cr[mask]))]
    depth = 1.0 - cr[local]
    if not math.isfinite(depth) or depth <= 0:
        return None
    threshold = 1.0 - depth / 2.0
    left = local
    right = local
    while left > 0 and cr[left - 1] <= threshold:
        left -= 1
    while right + 1 < len(x) and cr[right + 1] <= threshold:
        right += 1
    return float((x[right] - x[left]) * 1000.0) if right > left else 0.0


def measure(record, lib, key):
    """Shared raw/CR hull+parabola measurement with explicit working protocol."""
    protocol = PROTOCOLS[key]
    window, valid = protocol["window"], protocol["valid"]
    spectrum = lib.load(record)
    raw = spectrum.absorption_feature(*window, valid=valid, continuum=False)
    cr = spectrum.absorption_feature(*window, valid=valid, continuum=True)
    x, y = spectrum.window(*window)
    hull, crs = __import__("usgs_splib").features.continuum_removal(x, y)
    sigma = A.noise_sigma(y)
    median = float(np.median(y)) if len(y) else 1.0
    floor = max(0.003, 3.0 * sigma / median) if median else None
    depth = S.finite(cr.depth)
    return {
        "band_key": key, "protocol": S.validate_protocol(window, valid, True),
        "raw_center_nm": S.finite(raw.center) * 1000 if S.finite(raw.center) is not None else None,
        "CR_center_nm": S.finite(cr.center) * 1000 if S.finite(cr.center) is not None else None,
        "CR_discrete_nm": S.finite(cr.discrete) * 1000 if S.finite(cr.discrete) is not None else None,
        "CR_correction_nm": S.finite(cr.correction) * 1000 if S.finite(cr.correction) is not None else None,
        "CR_depth": depth, "CR_half_depth_width_nm": half_depth_width(x, crs, valid),
        "sampling_nm": S.finite(cr.sampling) * 1000 if S.finite(cr.sampling) is not None else None,
        "reliable": bool(cr.reliable), "edge_pinned": bool(cr.edge_pinned),
        "raw_reliable": bool(raw.reliable), "raw_edge_pinned": bool(raw.edge_pinned),
        "noise_sigma": sigma, "depth_floor_3sigma": floor,
        "signal_qualified": depth is not None and floor is not None and depth >= floor,
        "physical_absence_proven": False,
    }


def inventory(lib):
    rows = []
    for record in lib.search(name="Alunite"):
        html_path = lib.metadata.metaroot / record.meta_filename
        html = html_path.read_text(encoding="utf-8", errors="replace")
        full = lib.metadata.entry(record.meta_filename)
        description = section(html, "SAMPLE_DESCRIPTION:")
        composition = composition_note(record.name, html)
        measured_na = MN.evidence_from_metadata(
            record.name, record.sample_id, description, composition.get("text") or "",
        )
        formula = full.get("FORMULA") or ""
        analysis_type = section(html, "COMPOSITIONAL_ANALYSIS_TYPE:").split("#")[0].strip()
        mixed = any(marker.lower() in (record.name + " " + formula + " " + description).lower()
                    for marker in MIXTURE_MARKERS)
        rows.append({
            "name": record.name, "sample_id": record.sample_id,
            "sensor": record.sensor, "quality": record.quality, "mtype": record.mtype,
            "group": record.group, "file": record.location.name,
            "metadata_file": record.meta_filename,
            "oxides": full.get("oxides") or {}, "traces_ppm": full.get("traces_ppm") or {},
            "oxides_nd": full.get("oxides_nd") or {},
            "analysis_type": analysis_type or "unspecified",
            "has_measured_chemistry_table": bool(full.get("oxides")),
            "label_Na_fraction": label_composition(record.name),
            "composition_note": composition,
            "measured_composition": measured_na,
            "mixture_or_phase_review_required": mixed,
            "formula": formula,
            "sample_description": description[:1800],
            "spectroscopic_discussion": section(html, "SPECTROSCOPIC_DISCUSSION:")[:1800],
            "record_sha256": RRM.file_sha256(record.location),
            "metadata_sha256": RRM.file_sha256(html_path),
        })
    return rows


def qualified_parameter(measurement, parameter):
    """Return a parameter only when its raw/CR and signal QC support use."""
    if parameter == "raw_center_nm":
        qualified = measurement["raw_reliable"] and not measurement["raw_edge_pinned"]
    else:
        qualified = measurement["reliable"] and not measurement["edge_pinned"]
    if parameter == "CR_depth":
        qualified = qualified and measurement["signal_qualified"]
    return measurement.get(parameter) if qualified else None


def candidate_model(name, rows, parameter, key):
    """Label-target candidate only; no external validation or promotion."""
    points = [row for row in rows
              if qualified_parameter(row["measurements"][key], parameter) is not None]
    if len(points) < 3:
        return {"model_id": name, "state": "not_identifiable_insufficient_points",
                "n": len(points), "writeback_eligible": False}
    X = np.asarray([[point["measurements"][key][parameter], 1.0] for point in points], float)
    y = np.asarray([point["Na_label_fraction"] for point in points], float)
    fit = fit_ols(X, y)
    result = {
        "model_id": name, "band_key": key, "parameter": parameter,
        "response": "Na_label_fraction", "n": len(points),
        "entries": [point["sample_id"] for point in points],
        "fit": fit, "loo": loo_evaluation(X, y),
        "bootstrap": bootstrap_ci(X, y, reps=5000, seed=20261221),
        "label_not_independent_chemical_measurement": True,
        "independent_external_validation": False,
        "scientific_status": "candidate_not_promoted",
        "writeback_eligible": False,
    }
    return result


def direction(values):
    if any(value is None for value in values):
        return "unresolved_missing_parameter"
    if all(a < b for a, b in zip(values, values[1:])):
        return "increasing"
    if all(a > b for a, b in zip(values, values[1:])):
        return "decreasing"
    if len(set(values)) == 1:
        return "unchanged"
    return "nonmonotonic"


def run(root, out):
    out = S.ensure_absent(out)
    adapter = S.LibraryAdapter("usgs", root)
    lib = adapter.lib
    records = inventory(lib)
    by_id = collections.defaultdict(list)
    for row in records:
        by_id[row["sample_id"]].append(row)
    selected = {}
    selected_ids = {item[0] for item in COMPOSITION_450}
    selected_ids.update(item[0] for rows in TEMPERATURE.values() for item in rows)
    selected_ids.update(("CU91-217H", "CU91-217A", "CU91-217D", "CU91-217G1", "K"))
    for sample_id in sorted(selected_ids):
        candidates = by_id.get(sample_id) or []
        # Existing cards use these exact sensor/quality branches where available.
        preferred = [row for row in candidates if row["sensor"] == "ASDFR" and row["quality"] == "b"]
        if sample_id in {"CU91-217A"}:
            preferred = [row for row in candidates if row["sensor"] == "NIC4" and row["quality"] == "b"]
        if sample_id in {"CU91-217D"}:
            preferred = [row for row in candidates if row["sensor"] == "NIC4" and row["quality"] == "a"]
        if not preferred:
            preferred = [row for row in candidates if row["sensor"] == "NIC4" and row["quality"] == "a"]
        if not preferred:
            preferred = [row for row in candidates if row["sensor"] == "NIC4" and row["quality"] == "b"]
        if len(preferred) != 1:
            raise ValueError("selected USGS record is not unique: %s -> %d" % (sample_id, len(preferred)))
        selected[sample_id] = preferred[0]
    # Natural HS295 grain series: same chemistry, not independent compositions.
    grain_records = [row for row in records
                     if row["sensor"] == "ASDFR" and re.match(r"Alunite_HS295(?:\.|_|$)", row["name"])]
    measurement_rows = []
    for sample_id, row in selected.items():
        record = lib.get(sample_id, row["sensor"], exact=True)
        measurements = {key: measure(record, lib, key) for key in PROTOCOLS}
        measurement_rows.append({**row, "measurements": measurements})
    composition_rows = []
    for sample_id, fraction, label in COMPOSITION_450:
        row = next(row for row in measurement_rows if row["sample_id"] == sample_id)
        composition_rows.append({
            "sample_id": sample_id, "Na_label_fraction": fraction, "label": label,
            "label_source": "synthetic_preparation_and_entry_label_not_XRF_table",
            "temperature_C": 450.0, "measurements": row["measurements"],
        })
    models = []
    for key in PROTOCOLS:
        for parameter in ("raw_center_nm", "CR_center_nm", "CR_depth", "CR_half_depth_width_nm"):
            models.append(candidate_model("Na_label_vs_%s_%s" % (key, parameter),
                                          composition_rows, parameter, key))
    temperature_rows = []
    for endmember, entries in TEMPERATURE.items():
        for key in PROTOCOLS:
            for parameter in ("raw_center_nm", "CR_center_nm", "CR_depth", "CR_half_depth_width_nm"):
                values = []
                qualified_flags = []
                for sample_id, temp in entries:
                    row = next(row for row in measurement_rows if row["sample_id"] == sample_id)
                    measurement = row["measurements"][key]
                    value = qualified_parameter(measurement, parameter)
                    values.append(value)
                    qualified_flags.append(value is not None)
                temperature_rows.append({
                    "endmember": endmember, "band_key": key, "parameter": parameter,
                    "temperature_labels_C": [temp for _, temp in entries],
                    "entries": [sample_id for sample_id, _ in entries],
                    "values": values, "qualified_flags": qualified_flags,
                    "qualified_count": sum(qualified_flags),
                    "observed_direction": direction(values),
                    "absolute_temperature_prediction": False,
                    "independent_temperature_validation": False,
                })
    grain = []
    for row in grain_records:
        record = lib.get(row["sample_id"], "ASDFR", exact=True)
        grain.append({**row, "measurements": {key: measure(record, lib, key) for key in PROTOCOLS}})
    summary = {
        "schema": SCHEMA, "library_records_matching_Alunite": len(records),
        "unique_name_groups": len(by_id),
        "measured_chemistry_table_records": sum(row["has_measured_chemistry_table"] for row in records),
        "unique_measured_chemistry_tables": len({
            json.dumps(row["oxides"], sort_keys=True) for row in records if row["has_measured_chemistry_table"]
        }),
        "mixture_or_phase_review_records": sum(row["mixture_or_phase_review_required"] for row in records),
        "composition_conflict_records": sum(row["composition_note"]["possible_conflict"] for row in records),
        "composition_450C_label_count": len(composition_rows),
        "candidate_models": len(models),
        "identifiable_candidate_models": sum(row["fit"]["state"] == "identified" for row in models),
        "temperature_observation_tracks": len(temperature_rows),
        "absolute_temperature_predictions": 0,
        "independent_external_validation": False,
        "scientific_status": "candidate_not_promoted",
        "writeback_eligible": False, "main_library_modified": False,
        "protocols": PROTOCOLS,
        "boundary": "USGS candidate modeling only. Most synthetic compositions are labels, not independent chemistry; no model is promoted or used for automatic composition inversion.",
    }
    output = {
        "summary": summary, "inventory": records, "composition_450C": composition_rows,
        "candidate_models": models, "temperature_observations": temperature_rows,
        "HS295_grain_sensitivity": grain,
        "selected_records": {key: row["file"] for key, row in selected.items()},
    }
    directory = S.create_output(out)
    for name, value in output.items():
        S.write_json(directory / (name + ".json"), value)
    with (directory / "inventory.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "name", "sample_id", "sensor", "quality", "mtype", "file",
            "analysis_type", "has_measured_chemistry_table", "label_Na_fraction",
            "mixture_or_phase_review_required", "record_sha256", "metadata_sha256",
        ])
        writer.writeheader()
        for row in records:
            writer.writerow({key: row[key] for key in writer.fieldnames})
    lines = [
        "# USGS alunite spectral-parameter / composition candidate audit", "",
        "真实 USGS 全库筛选与带位重算完成。所有模型均为候选，未写回主库。", "",
        "- Alunite 名称记录：%d" % len(records),
        "- 含化学表的记录：%d（共享／重复分析已单独标记）" % summary["measured_chemistry_table_records"],
        "- 450C 制备标签系列：4 个样本，Na=0/0.56/0.78/1.0",
        "- 候选模型：%d；不是独立化学定标或自动成分反演。" % len(models),
        "- 绝对温度预测：0；独立外部验证：false。", "",
        "工作协议见 summary.json；raw/CR、传感器、标签／实测化学和多相边界不得混用。", "",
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
