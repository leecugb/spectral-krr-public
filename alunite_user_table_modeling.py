#!/usr/bin/env python3
"""Model only the user-supplied alunite X_Na table against frozen USGS geometry."""
import argparse
import collections
import csv
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from spectral_modeling.validation import evaluate_model

BANDS = ("OH_1.47", "alunite_1.77", "alunite_2.32")
PARAMETERS = ("raw_center_nm", "CR_center_nm", "CR_depth")


def load_table(path):
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    output = []
    for index, row in enumerate(rows, 1):
        group = "HS295_shared_chemistry" if row["canonical_name"].startswith("Alunite_HS295") else row["canonical_name"]
        if row["canonical_name"] in {"Alunite_GDS84_Na03", "Alunite_RES-9_Summitv_(400C)"}:
            locality_state = "metadata_supported"
        elif row["evidence_type"] == "synthetic_preparation_label":
            locality_state = "not_applicable_synthetic"
        else:
            locality_state = "user_supplied_not_verified_in_current_extract"
        output.append({
            **row,
            "user_row_id": index,
            "X_Na_fraction": row["X_Na_percent"] / 100.0,
            "specimen_group": group,
            "locality_verification": locality_state,
            "multiphase_review": row["canonical_name"] == "Alunite_RES-9_Summitv_(400C)",
        })
    return output


def map_records(table, measured):
    """Map all user rows, expanding a single NIC4 row to all its quality branches."""
    output = []
    grouped = collections.defaultdict(list)
    for row in table:
        grouped[(row["canonical_name"], row["sensor"])].append(row)
    for (name, sensor), rows in grouped.items():
        matches = [record for record in measured if record["name"] == name and record["sensor"] == sensor]
        matches.sort(key=lambda record: (record["quality"], record["file"]))
        if not matches:
            raise ValueError(f"user-table record not found: {name} {sensor}")
        if len(rows) == len(matches):
            pairs = zip(rows, matches)
            for user_row, record in pairs:
                output.append({**record, "user_table": user_row, "user_row_ids": [user_row["user_row_id"]]})
        elif len(rows) == 1:
            for record in matches:
                output.append({**record, "user_table": rows[0], "user_row_ids": [rows[0]["user_row_id"]]})
        else:
            raise ValueError(f"ambiguous user-row/record mapping: {name} {sensor}")
    return output


def _qualified(measurement, parameter):
    if parameter == "raw_center_nm":
        ok = measurement.get("raw_reliable") and not measurement.get("raw_edge_pinned")
    else:
        ok = measurement.get("reliable") and not measurement.get("edge_pinned")
    if parameter == "CR_depth":
        ok = ok and measurement.get("signal_qualified")
    return measurement.get(parameter) if ok else None


def _one_per_group(rows, band, parameter):
    priority = {"ASDNG": 0, "NIC4": 1, "ASDFR": 2, "BECK": 3}
    selected = {}
    for row in rows:
        if _qualified(row["measurements"][band], parameter) is None:
            continue
        group = row["user_table"]["specimen_group"]
        key = (priority.get(row["sensor"], 9), row["quality"], row["file"])
        if group not in selected or key < selected[group][0]:
            selected[group] = (key, row)
    return [value[1] for value in selected.values()]


def _model(model_id, rows, band, parameter, subset):
    points = []
    for row in rows:
        value = _qualified(row["measurements"][band], parameter)
        if value is not None:
            points.append((row, float(value)))
    base = {
        "model_id": model_id,
        "band_key": band,
        "parameter": parameter,
        "response": "user_table_XNa_fraction",
        "subset": subset,
        "n": len(points),
        "entries": [row["name"] for row, value in points],
        "record_files": [row["file"] for row, value in points],
        "specimen_groups": [row["user_table"]["specimen_group"] for row, value in points],
        "evidence_types": sorted({row["user_table"]["evidence_type"] for row, value in points}),
        "sensors": sorted({row["sensor"] for row, value in points}),
        "measurement_types": sorted({row["mtype"] for row, value in points}),
        "multiphase_record_count": sum(row["user_table"]["multiphase_review"] for row, value in points),
        "table_is_not_independent_validation": True,
        "independent_external_validation": False,
        "automatic_composition_inversion_allowed": False,
        "scientific_status": "candidate_not_promoted",
        "writeback_eligible": False,
    }
    groups = [row["user_table"]["specimen_group"] for row, value in points]
    if len(points) < 3 or len(set(groups)) < 3:
        return {**base, "state": "not_identifiable_insufficient_points_or_specimen_groups"}
    X = np.asarray([[value, 1.0] for row, value in points])
    y = np.asarray([row["user_table"]["X_Na_fraction"] for row, value in points])
    if len(np.unique(X[:, 0])) < 2:
        return {**base, "state": "not_identifiable_constant_predictor"}
    evaluated = evaluate_model(X, y, groups=groups, bootstrap_reps=5000, seed=20261221)
    return {
        **base,
        "state": evaluated["fit"]["state"],
        "observed_values": y.tolist(),
        "predictor_values": X[:, 0].tolist(),
        **evaluated,
        "validation_grouping": "shared_chemistry_or_specimen_records_stay_in_the_same_fold",
    }


def build_models(rows):
    models = []
    for band in BANDS:
        for parameter in ("raw_center_nm", "CR_center_nm"):
            models.append(_model(f"user_table_all_{band}_{parameter}", rows, band, parameter, "all_user_table_records"))
            one = _one_per_group(rows, band, parameter)
            selected = _model(f"user_table_one_per_group_{band}_{parameter}", one, band, parameter, "one_record_per_shared_specimen_or_chemistry_group")
            selected["record_selection_rule"] = "qualified_ASDNG_then_NIC4_then_ASDFR_then_BECK; deterministic quality/file tie-break"
            models.append(selected)
            no_endmember = [row for row in rows if row["user_table"]["evidence_type"] != "endmember_assignment_not_measured"]
            models.append(_model(f"user_table_exclude_endmember_{band}_{parameter}", no_endmember, band, parameter, "exclude_SUSTDA_endmember_assignment"))
        aa = [row for row in rows if row["user_table"]["evidence_type"] == "atomic_absorption_measured"]
        models.append(_model(f"user_table_atomic_absorption_{band}_raw_center_nm", aa, band, "raw_center_nm", "atomic_absorption_only"))
        depth_scopes = (
            ("all", rows),
            ("one_per_group", _one_per_group(rows, band, "CR_depth")),
            ("exclude_endmember", [row for row in rows if row["user_table"]["evidence_type"] != "endmember_assignment_not_measured"]),
        )
        for scope, scoped_rows in depth_scopes:
            for mtype in sorted({row["mtype"] for row in scoped_rows}):
                subset = [row for row in scoped_rows if row["mtype"] == mtype]
                models.append(_model(f"user_table_{scope}_{mtype}_{band}_CR_depth", subset, band, "CR_depth", f"{scope}_mtype_{mtype}_only"))
    return models


def run(table_path, report, out):
    table = load_table(table_path)
    measured = json.loads((Path(report) / "fixed_endpoint_measurements.json").read_text(encoding="utf-8"))
    rows = map_records(table, measured)
    models = build_models(rows)
    evidence_types = dict(sorted(collections.Counter(row["user_table"]["evidence_type"] for row in rows).items()))
    summary = {
        "schema": "alunite-user-table-fixed-endpoint/1.0",
        "user_rows": len(table),
        "mapped_records": len(rows),
        "unique_names": len({row["name"] for row in rows}),
        "specimen_or_shared_chemistry_groups": len({row["user_table"]["specimen_group"] for row in rows}),
        "evidence_types": evidence_types,
        "HS295_family_is_one_shared_chemistry_group": True,
        "SUSTDA_endmember_assignment_is_not_measured": True,
        "candidate_models": len(models),
        "identifiable_models": sum(row.get("fit", {}).get("state") == "identified" for row in models),
        "additional_samples_outside_user_table_included": False,
        "synthetic_and_measured_evidence_pooled_as_identical": False,
        "table_is_not_independent_validation": True,
        "independent_external_validation": False,
        "automatic_composition_inversion_allowed": False,
        "scientific_status": "candidate_not_promoted",
        "writeback_eligible": False,
        "main_library_modified": False,
    }
    out = Path(out).resolve()
    if out.exists():
        raise FileExistsError("output directory must not exist: " + str(out))
    out.mkdir(parents=True)
    output_rows = [{
        "name": row["name"], "sample_id": row["sample_id"], "sensor": row["sensor"],
        "quality": row["quality"], "mtype": row["mtype"], "file": row["file"],
        "record_sha256": row["record_sha256"], "metadata_sha256": row["metadata_sha256"],
        **row["user_table"],
    } for row in rows]
    for name, value in (
        ("summary", summary),
        ("user_table_records", output_rows),
        ("user_table_candidates", models),
    ):
        (out / (name + ".json")).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    with (out / "user_table_inventory.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        fields = [
            "user_row_ids", "raw_name", "canonical_name", "locality", "sensor", "quality", "mtype",
            "X_Na_percent", "evidence_type", "specimen_group", "locality_verification",
            "multiphase_review", "file", "record_sha256", "metadata_sha256",
        ]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in output_rows:
            writer.writerow({key: row.get(key) for key in fields})
    (out / "README.md").write_text(
        "# 用户指定明矾石 X_Na 表建模\n\n"
        "仅使用用户给出的 19 行样品范围；GDS83 单行的两个 NIC4 质量分支均保留。\n"
        "HS295 系列为共享化学证据组；SUSTDA-20 为端元归属而非实测，并保留排除它的敏感性模型。\n"
        "所有结果为候选，不是独立验证，不自动成分反演或写回主库。\n",
        encoding="utf-8", newline="\n",
    )
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table", type=Path, default=ROOT / "config" / "alunite_user_na_table.json")
    parser.add_argument("--report", type=Path, default=ROOT / "reports" / "alunite-fixed-endpoint-v3")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.table, args.report, args.out), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
