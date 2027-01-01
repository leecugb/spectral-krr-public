#!/usr/bin/env python3
"""Versioned, non-scientific migration to stable (entry, UID) feature identity."""
import argparse
import collections
import copy
import csv
import datetime
import hashlib
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atomic_writes import atomic_write_many, writer_lock
from import_verdict import content_sha256, ensure_vc

IDENTITY = {
    "primary_key": ["entry", "uid"],
    "uid_scope": "sample",
    "note": "Use (entry, uid) for feature joins and adjudication; wavelength and prose are mutable attributes, not identity.",
}
REVIEW_FIELDS = [
    "reviewer",
    "reviewed_at",
    "review_confidence",
    "review_evidence",
    "source_change_id",
    "source_export_revision",
]
PATHS = {
    "library": "sample_parse_library.json",
    "band": "band_kb.json",
    "semantic": "semantic_feature_table.json",
    "semantic_csv": "semantic_feature_table.csv",
    "ledger": "parse_review_ledger.csv",
    "journal": "expert_adjudications.json",
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def legacy_identity(feature):
    return (
        feature["entry"],
        tuple(feature.get("mention_ids", [])),
        feature["wavelength"],
        feature["feature_type"],
    )


def with_uid(feature, uid):
    result = {}
    for key, value in feature.items():
        result[key] = value
        if key == "entry":
            result["uid"] = uid
    if "uid" not in result:
        result["uid"] = uid
    return result


def serialize_json(data):
    return json.dumps(data, ensure_ascii=False, indent=1) + "\n"


def serialize_csv(fields, rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        return list(reader.fieldnames), list(reader)


def run(args):
    root = args.root.resolve()
    paths = {name: root / relative for name, relative in PATHS.items()}
    before_file = {name: sha(path) for name, path in paths.items()}
    data = {
        name: json.loads(paths[name].read_text(encoding="utf-8"))
        for name in ("library", "band", "semantic")
    }
    for name, value in data.items():
        history = value.get("version_control", {}).get("history", [])
        if history and content_sha256(value) != history[-1].get("new_sha256"):
            raise ValueError(f"current {name} content does not match its version parent")

    features = [feature for sample in data["library"]["samples"] for feature in sample["features"]]
    library_keys = [(feature["entry"], feature.get("uid")) for feature in features]
    if any(not uid for _, uid in library_keys) or len(set(library_keys)) != len(library_keys):
        raise ValueError("library feature UIDs are missing or not unique within samples")
    identity_map = {legacy_identity(feature): feature for feature in features}
    if len(identity_map) != len(features):
        raise ValueError("legacy identity is not unique; automatic UID migration is unsafe")

    csv_fields, csv_rows = read_csv(paths["semantic_csv"])
    ledger_fields, ledger_rows = read_csv(paths["ledger"])
    complete = (
        all(feature.get("uid") for feature in data["band"]["expert_entries"])
        and all(feature.get("uid") for feature in data["semantic"]["entries"])
        and "uid" in csv_fields
        and all(field in ledger_fields for field in REVIEW_FIELDS)
        and paths["journal"].exists()
        and all(value.get("meta", {}).get("identity") == IDENTITY for value in data.values())
    )
    if complete:
        report = {
            "mode": "already-migrated",
            "stage": "feature_identity_v1",
            "scientific_content_changed": False,
            "features": len(features),
            "sha256_before": before_file,
            "sha256_after": before_file,
        }
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"mode": report["mode"], "features": len(features)}, indent=2))
        return
    if "uid" in csv_fields or any(field in ledger_fields for field in REVIEW_FIELDS) or paths["journal"].exists():
        raise ValueError("partial identity/review schema migration requires manual recovery")

    original = copy.deepcopy(data)
    original_csv = copy.deepcopy(csv_rows)
    original_ledger = copy.deepcopy(ledger_rows)
    for name, collection in (("band", data["band"]["expert_entries"]), ("semantic", data["semantic"]["entries"])):
        migrated = []
        for feature in collection:
            key = legacy_identity(feature)
            if key not in identity_map:
                raise ValueError(f"cannot resolve {name} feature identity: {key}")
            uid = identity_map[key]["uid"]
            if feature.get("uid") not in (None, uid):
                raise ValueError(f"conflicting existing UID on {name} feature: {key}")
            migrated.append(with_uid(feature, uid))
        collection[:] = migrated

    semantic_by_csv_key = {}
    for feature in data["semantic"]["entries"]:
        wavelength = "" if feature["wavelength"] is None else str(feature["wavelength"])
        key = (feature["entry"], feature["feature_type"], wavelength, feature["semantic"])
        if key in semantic_by_csv_key:
            raise ValueError(f"ambiguous semantic CSV migration key: {key}")
        semantic_by_csv_key[key] = feature
    if len(semantic_by_csv_key) != len(csv_rows):
        raise ValueError("semantic JSON/CSV row counts differ")
    for row in csv_rows:
        key = (row["entry"], row["feature_type"], row["wavelength"], row["semantic"])
        if key not in semantic_by_csv_key:
            raise ValueError(f"cannot resolve semantic CSV row: {key}")
        row["uid"] = semantic_by_csv_key[key]["uid"]
        row["computed_semantic"] = semantic_by_csv_key[key].get("computed_semantic", "")
        row["last_change_id"] = ""
    csv_fields = ["entry", "uid"] + [field for field in csv_fields if field not in ("entry", "uid", "computed_semantic", "last_change_id")] + ["computed_semantic", "last_change_id"]
    ledger_fields.extend(field for field in REVIEW_FIELDS if field not in ledger_fields)
    for row in ledger_rows:
        for field in REVIEW_FIELDS:
            row.setdefault(field, "")
    for value in data.values():
        value["meta"]["identity"] = copy.deepcopy(IDENTITY)

    # The migration may add identity and review metadata only.
    if data["library"]["samples"] != original["library"]["samples"]:
        raise ValueError("scientific library samples changed during identity migration")
    for name, key in (("band", "expert_entries"), ("semantic", "entries")):
        stripped = [{k: v for k, v in feature.items() if k != "uid"} for feature in data[name][key]]
        original_stripped = [{k: v for k, v in feature.items() if k != "uid"} for feature in original[name][key]]
        if stripped != original_stripped:
            raise ValueError(f"scientific {name} entries changed during identity migration")
    for before, after in zip(original_csv, csv_rows):
        if any(before[field] != after[field] for field in before):
            raise ValueError("scientific semantic CSV values changed during identity migration")
    for before, after in zip(original_ledger, ledger_rows):
        if any(before[field] != after[field] for field in before):
            raise ValueError("existing ledger values changed during review-schema migration")

    applied_at = args.applied_at or datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    for name, value in data.items():
        vc = ensure_vc(value)
        history = vc["history"]
        previous_hash = content_sha256(original[name])
        vc["previous_sha256"] = previous_hash
        vc["previous_change_id"] = history[-1]["change_id"] if history else None
        vc["revision"] = int(vc.get("revision", len(history))) + 1
        history.append({
            "change_id": "schema-feature-identity-v1",
            "revision": vc["revision"],
            "previous_change_id": vc["previous_change_id"],
            "applied_at": applied_at,
            "operation": "schema_migration",
            "source_sample": None,
            "source_export_revision": 0,
            "source_change_id": None,
            "previous_sha256": previous_hash,
            "new_sha256": content_sha256(value),
            "sha256_scope": "json_content_excluding_version_control",
            "changes": {
                "schema": "feature_identity_v1",
                "features": len(features),
                "scientific_content_changed": False,
            },
        })

    writes = {paths[name]: serialize_json(data[name]) for name in data}
    writes[paths["semantic_csv"]] = serialize_csv(csv_fields, csv_rows)
    writes[paths["ledger"]] = serialize_csv(ledger_fields, ledger_rows)
    journal = {"format": 1, "revision": 0, "previous_event_sha256": None, "events": []}
    writes[paths["journal"]] = serialize_json(journal)
    after_file = {name: hashlib.sha256(writes[path].encode("utf-8")).hexdigest() for name, path in paths.items()}
    duplicate_keys = collections.Counter(
        (feature["entry"], feature["feature_type"], feature["wavelength"]) for feature in features
    )
    duplicates = [
        {"entry": key[0], "feature_type": key[1], "wavelength": key[2], "rows": count}
        for key, count in sorted(duplicate_keys.items(), key=lambda item: (item[0][0], item[0][1], str(item[0][2])))
        if count > 1
    ]
    if args.apply:
        atomic_write_many(writes)
        if {name: sha(path) for name, path in paths.items()} != after_file:
            raise ValueError("post-write hash mismatch")
    report = {
        "mode": "applied" if args.apply else "dry-run",
        "stage": "feature_identity_v1",
        "scientific_content_changed": False,
        "features": len(features),
        "duplicate_legacy_csv_identities_now_addressable": len(duplicates),
        "duplicate_legacy_identities": duplicates,
        "review_fields_added": REVIEW_FIELDS,
        "content_sha256_before": {name: content_sha256(original[name]) for name in data},
        "content_sha256_after": {name: content_sha256(data[name]) for name in data},
        "sha256_before": before_file,
        "sha256_after": after_file,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "mode": report["mode"],
        "features": len(features),
        "duplicate_legacy_csv_identities_now_addressable": len(duplicates),
        "files": len(writes),
    }, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--applied-at")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with writer_lock(args.root.resolve()):
        run(args)


if __name__ == "__main__":
    main()
