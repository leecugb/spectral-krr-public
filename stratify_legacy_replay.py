#!/usr/bin/env python3
"""Stratify the frozen legacy replay by AI-pre-audit proposition categories.

The categories remain pending expert confirmation. This script only re-tabulates
existing evidence and never modifies the replay, library or adjudications.
"""
import argparse
import collections
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    replay = args.replay.resolve()
    audit_path = args.audit.resolve()
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    labels = {
        (row["entry"], row["sentence_id"], float(row["target_um"])): row
        for row in audit["rows"] if row["audit_id"].startswith("E")
    }
    pairs_path = replay / "pairs.csv"
    with pairs_path.open(encoding="utf-8-sig", newline="") as handle:
        pairs = list(csv.DictReader(handle))
    if len(pairs) != len(labels):
        raise ValueError(f"replay/audit cardinality mismatch: {len(pairs)} != {len(labels)}")

    rows = []
    for pair in pairs:
        key = (pair["entry"], pair["sid"], float(pair["target"]))
        if key not in labels:
            raise ValueError(f"missing audit label for {key}")
        label = labels[key]
        review = label["pre_audit"]
        category = review["category"]
        polarities = {
            feature.get("polarity")
            for feature in label["same_sentence_features"]
            if feature.get("wavelength") is not None
            and abs(float(feature["wavelength"]) - key[2]) <= 1e-6
        }
        polarity = polarities.pop() if len(polarities) == 1 else "review_required"
        rows.append({
            "audit_id": label["audit_id"], "entry": key[0], "sentence_id": key[1],
            "target_um": key[2], "category": category, "polarity": polarity,
            "raw_grade": int(pair["raw"]), "filtered_grade": int(pair["filtered"]),
            "raw_positive": int(pair["raw"]) >= 1, "filtered_positive": int(pair["filtered"]) >= 1,
            "changed": int(pair["raw"]) != int(pair["filtered"]), "status": pair["status"],
            "expert_status": "pending_expert_confirmation",
        })
    if len({(row["entry"], row["sentence_id"], row["target_um"]) for row in rows}) != len(rows):
        raise ValueError("duplicate replay/audit binding")

    grouped = {}
    for category in sorted({row["category"] for row in rows}):
        subset = [row for row in rows if row["category"] == category]
        grouped[category] = {
            "targets": len(subset),
            "samples": len({row["entry"] for row in subset}),
            "sentences": len({(row["entry"], row["sentence_id"]) for row in subset}),
            "raw_positive": sum(row["raw_positive"] for row in subset),
            "filtered_positive": sum(row["filtered_positive"] for row in subset),
            "changed": sum(row["changed"] for row in subset),
            "changed_status": dict(collections.Counter(row["status"] for row in subset if row["changed"])),
            "polarities": dict(collections.Counter(row["polarity"] for row in subset)),
        }
    summary = {
        "schema": "legacy-replay-type-stratification/1.0",
        "library_revision": json.loads((replay / "summary.json").read_text(encoding="utf-8"))["library_revision"],
        "source_pairs_sha256": sha256(pairs_path),
        "source_audit_sha256": sha256(audit_path),
        "targets": len(rows),
        "samples": len({row["entry"] for row in rows}),
        "sentences": len({(row["entry"], row["sentence_id"]) for row in rows}),
        "raw_positive": sum(row["raw_positive"] for row in rows),
        "filtered_positive": sum(row["filtered_positive"] for row in rows),
        "changed": sum(row["changed"] for row in rows),
        "categories": grouped,
        "pending_expert_confirmation": len(rows),
        "corrected_experiment": False,
        "automatic_writeback": False,
        "boundary": "A post-hoc re-tabulation of the legacy extractor using AI pre-audit labels, not a corrected or expert-validated experiment.",
    }
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (out / "transitions.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
