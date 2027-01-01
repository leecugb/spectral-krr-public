#!/usr/bin/env python3
"""Repair F010 derived fields using its adjudicated local-CR shoulder model."""
import argparse
import copy
import hashlib
import html
import json
import re
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from adjudication_common import (
    card_payload_sha256, endpoint_capabilities, event_sha256,
    export_payload_sha256, json_variable, review_baseline, sample_sha256, validate_journal,
)
from apply_B003_reaudit import computed_cell, replace_row
from apply_B030_reaudit import sha
from atomic_writes import atomic_write_many, writer_lock
from B033_geometry import fingerprint_shoulder_geometry, numeric_values
from embed_feature_fingerprints import details_html
from import_verdict import content_sha256, replace_baseline_variable, validate_version_history_chain, write_csv
from normalize_feature_semantic_tables import visible_rows

ENTRY = "Muscov+Jaros CU93-314 coating"
CARD = "017_Muscov+Jaros_CU93-314_coating.html"
PROFILE = "fingerprint_endpoint_linear_CR_shoulder_morphology_v1"
START_REVISION = 1148
START_JOURNAL = 1147
AXIS_SHA = "b4c83d7b62a5148b9305a17f958a8cdcea4eaeaa26f2dc9e1ec05bdca25a437e"
RECORD_SHA = "b3c117e932d71bf38798e3adf73cf417fbfd4f67b96f7a92f65433a6e7bd2f1b"


def dumps(value):
    return json.dumps(value, ensure_ascii=False, indent=1) + "\n"


def read_csv(path):
    import csv
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        return reader.fieldnames, list(reader)


def one(rows):
    matches = [row for row in rows if row.get("entry") == ENTRY and row.get("uid") == "F010"]
    if len(matches) != 1:
        raise ValueError("F010 identity missing or ambiguous")
    return matches[0]


def run(args):
    root = args.root.resolve()
    paths = {
        "library": root / "sample_parse_library.json", "band": root / "band_kb.json",
        "semantic": root / "semantic_feature_table.json", "semantic_csv": root / "semantic_feature_table.csv",
        "ledger": root / "parse_review_ledger.csv", "groups": root / "group_rules_v3.json",
        "group_meta": root / "group_rules_v3_meta.json", "calibration": root / "modifier_calibration.json",
        "index": root / "sample_parse_cards_20261022/sample_parse_cards/index.html",
        "card": root / "sample_parse_cards_20261022/sample_parse_cards" / CARD,
        "journal": root / "expert_adjudications.json",
    }
    library = json.loads(paths["library"].read_text(encoding="utf-8"))
    band = json.loads(paths["band"].read_text(encoding="utf-8"))
    semantic = json.loads(paths["semantic"].read_text(encoding="utf-8"))
    journal = json.loads(paths["journal"].read_text(encoding="utf-8"))
    if library["version_control"]["revision"] != START_REVISION or journal["revision"] != START_JOURNAL:
        raise ValueError("unexpected starting revision")
    for name, data in (("library", library), ("band", band), ("semantic", semantic)):
        validate_version_history_chain(data, name)
    validate_journal(journal)
    sample = next(sample for sample in library["samples"] if sample["entry"] == ENTRY)
    sample_before = copy.deepcopy(sample)
    features_before = {
        (item["entry"], current["uid"]): copy.deepcopy(current)
        for item in library["samples"] for current in item["features"]
    }
    old_feature = next(feature for feature in sample["features"] if feature["uid"] == "F010")
    feature = copy.deepcopy(old_feature)
    if feature.get("status") != "ok" or feature.get("vector") or feature.get("computed_semantic") != "geometry_unresolved":
        raise ValueError("F010 starting state mismatch")
    if feature.get("feature_type") != "peak" or feature.get("wavelength") != 1.08:
        raise ValueError("F010 source identity mismatch")
    parts = feature["spectral_fingerprint"]["parts"]
    if len(parts) != 1 or (parts[0].get("left"), parts[0].get("right"), parts[0].get("sensor")) != (0.978, 1.24, "BECK"):
        raise ValueError("F010 fingerprint baseline mismatch")
    part = parts[0]
    base = args.usgs.resolve() / "ASCIIdata" / "ASCIIdata_splib07a"
    axis_path = base / "splib07a_Wavelengths_BECK_Beckman_0.2-3.0_microns.txt"
    records = [path for path in base.rglob(feature["source"]["record"]) if "errorbars" not in path.parts]
    if len(records) != 1:
        raise ValueError("F010 official record missing or ambiguous")
    record_path = records[0]
    if sha(axis_path) != AXIS_SHA or sha(record_path) != RECORD_SHA:
        raise ValueError("F010 official source hash mismatch")
    x = numeric_values(axis_path)
    y = numeric_values(record_path)
    valid = np.isfinite(x) & np.isfinite(y) & (np.asarray(y) > -1e30)
    x = list(np.asarray(x)[valid])
    y = list(np.asarray(y)[valid])
    vector = fingerprint_shoulder_geometry(x, y, feature["wavelength"], part["left"], part["right"])
    if vector["cr_morphology_max_at_endpoint"] or vector["cr_morphology_prominence"] <= 0:
        raise ValueError("F010 local CR shoulder morphology unresolved")
    if vector["raw_monotonic_fraction"] != 1.0:
        raise ValueError("F010 current raw wing is not the adjudicated monotonic rising interval")
    computed = (
        "local CR shoulder morphology on the long-wavelength side of F008 "
        f"(fingerprint={vector['fingerprint_interval'][0]:.4f}–{vector['fingerprint_interval'][1]:.4f} µm; "
        f"CR morphology maximum near {vector['cr_morphology_max_pos']:.4f} µm); "
        "not an independent reflectance-peak or secondary-absorption-center assignment"
    )
    reason = "user_created; adjudicated local CR shoulder morphology validated on official BECK record; no independent reflectance peak implied"
    feature.update({"geometry_profile": PROFILE, "vector": vector, "computed_semantic": computed, "reason": reason})
    # Preserve the source semantic and peak label; only derived fields change.
    feature["semantic"] = old_feature["semantic"]
    target = next(current for current in sample["features"] if current["uid"] == "F010")
    target.clear()
    target.update(copy.deepcopy(feature))
    semantic_feature = one(semantic["entries"])
    band_feature = one(band["expert_entries"])
    for mirror in (semantic_feature, band_feature):
        for key in ("status", "geometry_profile", "vector", "reason", "computed_semantic", "source"):
            mirror[key] = copy.deepcopy(feature[key])
    csv_fields, csv_rows = read_csv(paths["semantic_csv"])
    ledger_fields, ledger_rows = read_csv(paths["ledger"])
    for row in (one(csv_rows), one(ledger_rows)):
        row["status"] = "ok"
        row["reason"] = reason
        row["computed_semantic"] = computed
    csv_row = one(csv_rows)
    for key in ("width", "point_count"):
        if key in csv_row and vector.get(key) is not None:
            csv_row[key] = str(vector[key])
    next_revision = START_REVISION + 1
    change_id = f"{ENTRY}-r{next_revision}"
    export_revision = max([
        item.get("source_export_revision", 0) for item in library["version_control"]["history"]
        if item.get("source_sample") == ENTRY
    ] or [0]) + 1
    review = {
        "reviewer": "", "rationale": "Repair F010 derived fields only: preserve the adjudicated F008 main-absorption to right-shoulder model; compute local CR wing morphology on the current BECK fingerprint without asserting an independent reflectance peak or secondary-absorption center.",
        "confidence": "not_assessed", "evidence_refs": ["feature:F008", "feature:F010", "record:" + feature["source"]["record"]],
        "reviewed_at": args.applied_at,
    }
    ledger = one(ledger_rows)
    ledger.update({
        "verdict": "corrected", "note": review["rationale"], "reviewed_at": args.applied_at,
        "review_confidence": "not_assessed", "review_evidence": ";".join(review["evidence_refs"]),
        "source_change_id": change_id, "source_export_revision": str(export_revision),
    })
    original_card = paths["card"].read_text(encoding="utf-8")
    text = original_card
    before_visible = {row["uid"]: [" ".join(cell.split()) for cell in row["cells"]] for row in visible_rows(text)}
    geometry = f"CR_morphology_max={vector['cr_morphology_max_pos']:.4f} range={vector['cr_morphology_range']:.4f}"
    text = replace_row(text, "F010", {5: computed_cell(computed), 6: geometry + details_html(feature)})
    expected = copy.deepcopy(before_visible)
    expected["F010"][5] = computed
    expected["F010"][6] = geometry + " ".join(html.unescape(re.sub(r"<[^>]+>", "", details_html(feature))).split())
    after_visible = {row["uid"]: [" ".join(cell.split()) for cell in row["cells"]] for row in visible_rows(text)}
    if after_visible != expected:
        raise ValueError("F010 card visible mismatch")
    handles = json_variable(original_card, "HANDLES")
    if (handles["F010"].get("L"), handles["F010"].get("R")) != (0.978, 1.24):
        raise ValueError("F010 handles changed")
    if "bp" in handles["F010"]:
        raise ValueError("F010 must not acquire an independent peak-center handle")
    text = replace_baseline_variable(text, "ENDPOINT_CAPABILITIES", endpoint_capabilities(sample, handles))
    if json_variable(text, "SPECTRA") != json_variable(original_card, "SPECTRA"):
        raise ValueError("F010 spectra changed")
    baseline = review_baseline(sample, ledger_rows, text, change_id, {"verdict": "corrected", **review}, source_export_revision=export_revision)
    text = replace_baseline_variable(text, "REVIEW_BASELINE", baseline)
    surface_before = {name: sha(path) for name, path in paths.items() if name != "journal"}
    content_before = {
        name: data["version_control"]["history"][-1]["new_sha256"]
        for name, data in (("library", library), ("band", band), ("semantic", semantic))
    }
    content_after = {name: content_sha256(data) for name, data in (("library", library), ("band", band), ("semantic", semantic))}
    status_change = {
        "F010": {
            "before": {key: old_feature.get(key) for key in ("status", "reason", "vector", "computed_semantic", "geometry_profile")},
            "after": {key: feature.get(key) for key in ("status", "reason", "vector", "computed_semantic", "geometry_profile")},
        }
    }
    provenance = {
        "F010": {
            "axis": axis_path.name, "axis_sha256": AXIS_SHA,
            "record": str(record_path.relative_to(base)).replace("\\", "/"), "record_sha256": RECORD_SHA,
            "geometry_algorithm": PROFILE, "continuum_method": vector["continuum_method"],
            "independent_reflectance_peak_implied": False, "secondary_absorption_center_implied": False,
        }
    }
    change_details = {
        "effective_operation": "local_CR_shoulder_derived_field_repair",
        "status_changes": status_change, "source_provenance": provenance,
        "main_absorption_uid": "F008", "shoulder_uid": "F010",
        "scientific_model_reopened": False, "mechanism_independently_proven": False,
        "source_sentences_changed": False,
    }
    previous_change = library["version_control"]["history"][-1]["change_id"]
    base_source_ids = [
        item["change_id"] for item in library["version_control"]["history"]
        if item.get("source_sample") == ENTRY
    ]
    base_source_change = base_source_ids[-1] if base_source_ids else None
    for name, data in (("library", library), ("band", band), ("semantic", semantic)):
        vc = data["version_control"]
        vc["revision"] = next_revision
        vc["previous_sha256"] = content_before[name]
        vc["previous_change_id"] = previous_change
        vc["history"].append({
            "change_id": change_id, "revision": next_revision, "previous_change_id": previous_change,
            "applied_at": args.applied_at, "operation": "local_CR_shoulder_derived_field_repair",
            "revert_of": None, "verdict": "corrected", "review": copy.deepcopy(review),
            "source_sample": ENTRY, "source_export_revision": export_revision,
            "source_change_id": "f010-local-cr-shoulder-20261229", "source_export_sha256": export_payload_sha256(change_details),
            "previous_sha256": content_before[name], "new_sha256": content_after[name],
            "sha256_scope": "json_content_excluding_version_control", "journal_event_id": change_id,
            "changes": {"status_changes": ["F010"]}, "change_details": copy.deepcopy(change_details),
        })
    surface_values = {
        "library": dumps(library), "band": dumps(band), "semantic": dumps(semantic),
        "semantic_csv": write_csv(csv_fields, csv_rows), "ledger": write_csv(ledger_fields, ledger_rows),
        "groups": paths["groups"].read_text(encoding="utf-8"), "group_meta": paths["group_meta"].read_text(encoding="utf-8"),
        "calibration": paths["calibration"].read_text(encoding="utf-8"), "index_readonly": paths["index"].read_text(encoding="utf-8"),
        "card": text,
    }
    surface_after = {name: hashlib.sha256(value.encode("utf-8")).hexdigest() for name, value in surface_values.items()}
    previous_event = journal["events"][-1]
    event = {
        "format": 1, "event_type": "adjudication", "operation": "local_CR_shoulder_derived_field_repair",
        "revert_of": None, "event_id": change_id, "revision": len(journal["events"]) + 1,
        "parent_event_id": previous_event["event_id"], "previous_event_sha256": previous_event["event_sha256"],
        "sample": ENTRY, "verdict": "corrected", "review": copy.deepcopy(review), "applied_at": args.applied_at,
        "source_export": {"schema_version": 3, "revision": export_revision, "change_id": "f010-local-cr-shoulder-20261229", "sha256": export_payload_sha256(change_details)},
        "base": {
            "source_change_id": base_source_change, "sample_sha256": sample_sha256(sample_before),
            "card_payload_sha256": card_payload_sha256(original_card), "core_content_sha256": content_before,
        },
        "changes": {
            **copy.deepcopy(change_details),
            "feature_snapshots": {"F010": {"before": old_feature, "after": copy.deepcopy(feature)}},
            "mirror_snapshots": {"F010": {
                "before": {
                    "semantic": copy.deepcopy(one(json.loads(paths["semantic"].read_text(encoding="utf-8"))["entries"])),
                    "band": copy.deepcopy(one(json.loads(paths["band"].read_text(encoding="utf-8"))["expert_entries"])),
                },
                "after": {"semantic": copy.deepcopy(semantic_feature), "band": copy.deepcopy(band_feature)},
            }},
            "cluster_snapshots": [],
        },
        "surface_sha256_before": surface_before, "surface_sha256_after": surface_after,
    }
    event["event_sha256"] = event_sha256(event)
    journal["events"].append(event)
    journal["revision"] = len(journal["events"])
    journal["previous_event_sha256"] = event["event_sha256"]
    if [item["sentences"] for item in library["samples"]] != [item["sentences"] for item in json.loads(paths["library"].read_text(encoding="utf-8"))["samples"]]:
        raise ValueError("source sentences changed")
    for item in library["samples"]:
        for current in item["features"]:
            if (item["entry"], current["uid"]) != (ENTRY, "F010") and current != features_before[(item["entry"], current["uid"])]:
                raise ValueError("non-target feature changed")
    for name, data in (("library", library), ("band", band), ("semantic", semantic)):
        validate_version_history_chain(data, name)
    validate_journal(journal)
    writes = {
        paths["library"]: dumps(library), paths["band"]: dumps(band), paths["semantic"]: dumps(semantic),
        paths["semantic_csv"]: write_csv(csv_fields, csv_rows), paths["ledger"]: write_csv(ledger_fields, ledger_rows),
        paths["card"]: text, paths["journal"]: dumps(journal),
    }
    before_hashes = {name: sha(path) for name, path in paths.items()}
    after_hashes = dict(before_hashes)
    for name, path in paths.items():
        if path in writes:
            after_hashes[name] = hashlib.sha256(writes[path].encode("utf-8")).hexdigest()
    plan_input = {"schema": "f010-shoulder-derived-repair/1.0", "applied_at": args.applied_at, "change_id": change_id, "sha256_before": before_hashes, "sha256_after": after_hashes}
    plan_id = hashlib.sha256(json.dumps(plan_input, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
    if args.expect_plan and args.expect_plan != plan_id:
        raise ValueError(f"plan mismatch: expected {args.expect_plan}, computed {plan_id}")
    report = {
        "schema": "f010-shoulder-derived-repair/1.0", "mode": "applied" if args.apply else "dry-run",
        "plan_id": plan_id, "change_id": change_id, "applied_at": args.applied_at,
        "geometry_profile": PROFILE, "vector": vector, "computed_semantic": computed,
        "scientific_model_reopened": False, "independent_reflectance_peak_implied": False,
        "secondary_absorption_center_implied": False, "source_sentences_changed": False,
        "sha256_before": before_hashes, "sha256_after": after_hashes,
    }
    if args.apply:
        atomic_write_many(writes)
        if {name: sha(path) for name, path in paths.items()} != after_hashes:
            raise ValueError("post-write hash mismatch")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"mode": report["mode"], "plan_id": plan_id, "change_id": change_id, "cr_morphology_max_pos": vector["cr_morphology_max_pos"], "cr_morphology_prominence": vector["cr_morphology_prominence"], "raw_monotonic_fraction": vector["raw_monotonic_fraction"]}, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--usgs", type=Path, required=True)
    parser.add_argument("--applied-at", required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--expect-plan")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with writer_lock(args.root.resolve()):
        run(args)


if __name__ == "__main__":
    main()
