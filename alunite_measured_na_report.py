#!/usr/bin/env python3
"""Build measured-Na alunite candidates from a frozen fixed-endpoint report."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import alunite_measured_na as MN


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(report, out):
    report = Path(report).resolve()
    out = Path(out).resolve()
    if out.exists():
        raise FileExistsError("output directory must not exist: " + str(out))
    source_path = report / "fixed_endpoint_measurements.json"
    rows = json.loads(source_path.read_text(encoding="utf-8"))
    for row in rows:
        row["measured_composition"] = MN.evidence_from_metadata(
            row["name"], row["sample_id"],
            row.get("sample_description"), row.get("composition_note", {}).get("text"),
        )
    evidence = MN.evidence_rows(rows)
    models = MN.build_models(rows)
    evidence_summary = MN.evidence_summary(rows)
    source_summary = json.loads((report / "summary.json").read_text(encoding="utf-8"))
    summary = {
        "schema": "alunite-measured-Na-fixed-endpoint/1.0",
        "source_report": str(report.relative_to(ROOT) if report.is_relative_to(ROOT) else report),
        "source_measurement_sha256": sha256(source_path),
        "source_summary_sha256": sha256(report / "summary.json"),
        "input_mode": "frozen_v3_official_measurements_and_metadata_replay_not_a_new_USGS_inventory_run",
        "source_records": source_summary["records"],
        "source_name_groups": source_summary["name_groups"],
        "structured_oxide_table_records": source_summary["measured_chemistry_table_records"],
        "unique_structured_oxide_tables": source_summary["unique_measured_chemistry_tables"],
        "textual_measured_Na_records": evidence_summary["records"],
        "textual_measured_Na_name_groups": evidence_summary["name_groups"],
        "textual_measured_Na_specimen_groups": evidence_summary["specimen_groups"],
        "textual_measured_Na_names": evidence_summary["names"],
        "measurement_methods": evidence_summary["methods"],
        "multiphase_alunite_records": evidence_summary["multiphase_alunite_records"],
        "preparation_label_models_kept_separate": source_summary["candidate_models"],
        "measured_Na_candidate_models": len(models),
        "identifiable_measured_Na_models": sum(row.get("fit", {}).get("state") == "identified" for row in models),
        "record_count_is_independent_chemical_sample_size": False,
        "synthetic_labels_pooled_with_measured_Na": False,
        "independent_external_validation": False,
        "automatic_composition_inversion_allowed": False,
        "absolute_temperature_predictions_added": 0,
        "scientific_status": "candidate_not_promoted",
        "writeback_eligible": False,
        "main_library_modified": False,
    }
    out.mkdir(parents=True, exist_ok=False)
    for name, value in (
        ("summary", summary),
        ("measured_composition_evidence", evidence),
        ("measured_composition_candidates", models),
    ):
        (out / (name + ".json")).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8", newline="\n",
        )
    with (out / "measured_Na_inventory.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        fields = [
            "name", "sample_id", "sensor", "quality", "mtype", "file",
            "measured_Na_fraction", "measured_K_fraction", "measurement_method",
            "evidence_scope", "multiphase_alunite_scope", "specimen_group",
            "has_structured_oxide_table", "record_sha256", "metadata_sha256",
        ]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in evidence:
            writer.writerow({key: row.get(key) for key in fields})
    readme = """# 明矾石文本型实测 Na/K 固定端点候选建模

输入为冻结的 v3 官方固定端点测量与元数据，不是一次新的 USGS 全库检索。

- 文本型实测 Na/K 与名称／合成制备标签分开。
- 同一化学证据的多条记录不视为独立化学测量。
- CU91-217H/H1 使用共享标本组留出。
- 多相 bulk 组成保留审查标记，不提升为纯端元。
- 位置模型与 CR 深度模型分轨；CR 深度按 AREF/RREF 分层。
- 同时提供全记录、原子吸收子集和每个标本组一条记录的敏感性模型。
- 不用于未知样品自动成分反演，不写回主库。

复现：

```bash
python -I alunite_measured_na_report.py --report reports/alunite-fixed-endpoint-v3 --out reports/alunite-measured-na-next
```
"""
    (out / "README.md").write_text(readme, encoding="utf-8", newline="\n")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=ROOT / "reports" / "alunite-fixed-endpoint-v3")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    summary = run(args.report, args.out)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
