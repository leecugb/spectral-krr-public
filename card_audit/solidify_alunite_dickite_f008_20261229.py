#!/usr/bin/env python3
"""Repair 067 F008 using the adjudicated alunite/dickite truncation-shoulder model."""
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

ENTRY = "Alunite+Dickite  MV99-6-26b"
CARD = "067_Alunite+Dickite__MV99-6-26b.html"
PROFILE = "fingerprint_truncated_CR_shoulder_morphology_v1"
START_REVISION = 1150
START_JOURNAL = 1149
AXIS_SHA = "a1069d2e9278924bd4ba90fa85ced99a10640a31d8de5ba95216c632021b323a"
RECORD_SHA = "3c193b3aa39d49b9e049610b49e3033bcd10323050d87ed88d19ffad7bd2b42c"
RELATION = {
    "parent_uid": "F003", "truncated_by_uid": "F005", "shoulder_uid": "F008",
    "truncated_member_role": "alunite_short_wavelength_member",
    "masker_member_role": "dickite_long_wavelength_member",
    "basis": "current_card_F003.truncated_by_uid_and_user_adjudication_2026-12-29",
    "parent_component_relation_implied": False,
}


def dumps(value):
    return json.dumps(value, ensure_ascii=False, indent=1) + "\n"


def read_csv(path):
    import csv
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        return reader.fieldnames, list(reader)


def one(rows):
    matches = [row for row in rows if row.get("entry") == ENTRY and row.get("uid") == "F008"]
    if len(matches) != 1:
        raise ValueError("F008 identity missing or ambiguous")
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
    features_before = {(item["entry"], current["uid"]): copy.deepcopy(current) for item in library["samples"] for current in item["features"]}
    sentences_before = copy.deepcopy([item["sentences"] for item in library["samples"]])
    old_feature = next(feature for feature in sample["features"] if feature["uid"] == "F008")
    if old_feature.get("status") != "ok" or old_feature.get("vector") or old_feature.get("computed_semantic") != "geometry_unresolved":
        raise ValueError("F008 starting state mismatch")
    features = {feature["uid"]: feature for feature in sample["features"]}
    if features["F003"].get("truncated_by_uid") != "F005":
        raise ValueError("F003 truncation link mismatch")
    if "doublet" not in (features["F003"].get("modifiers") or []) or "doublet" not in (features["F005"].get("modifiers") or []):
        raise ValueError("F003/F005 doublet roles missing")
    parts = old_feature["spectral_fingerprint"]["parts"]
    if len(parts) != 1 or (parts[0].get("left"), parts[0].get("right"), parts[0].get("sensor")) != (1.418, 1.44, "ASDFR"):
        raise ValueError("F008 fingerprint baseline mismatch")
    base = args.usgs.resolve() / "ASCIIdata" / "ASCIIdata_splib07a"
    axis_path = base / "splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt"
    records = [path for path in base.rglob(old_feature["source"]["record"]) if "errorbars" not in path.parts]
    if len(records) != 1:
        raise ValueError("F008 official record missing or ambiguous")
    record_path = records[0]
    if sha(axis_path) != AXIS_SHA or sha(record_path) != RECORD_SHA:
        raise ValueError("F008 official source hash mismatch")
    x = numeric_values(axis_path)
    y = numeric_values(record_path)
    valid = np.isfinite(x) & np.isfinite(y) & (np.asarray(y) > -1e30)
    x = list(np.asarray(x)[valid])
    y = list(np.asarray(y)[valid])
    vector = fingerprint_shoulder_geometry(x, y, old_feature["wavelength"], 1.418, 1.44)
    if vector["cr_morphology_max_at_endpoint"] or vector["cr_morphology_prominence"] <= 0 or vector["raw_monotonic_fraction"] != 1.0:
        raise ValueError("F008 truncation shoulder geometry unresolved")
    vector.update({
        "method": "truncated_doublet_CR_shoulder_morphology", "geometry_model": "truncation_shoulder_v1",
        "truncation_relation": copy.deepcopy(RELATION),
        "independent_reflectance_peak_implied": False,
        "secondary_absorption_center_implied": False,
        "untruncated_member_physical_absence_proven": False,
        "mechanism_evaluated": False,
    })
    computed = (
        "local CR truncation shoulder formed when the long-wavelength member of F005 (Dickite doublet) "
        "truncates the short-wavelength member of F003 (alunite doublet); "
        f"CR morphology maximum near {vector['cr_morphology_max_pos']:.4f} µm on the "
        f"{vector['fingerprint_interval'][0]:.3f}–{vector['fingerprint_interval'][1]:.3f} µm fingerprint; "
        "not an independent reflectance peak or secondary-absorption-center assignment"
    )
    reason = "user_created; adjudicated truncation shoulder morphology validated on official ASDFR record; no independent reflectance peak implied"
    feature = next(feature for feature in sample["features"] if feature["uid"] == "F008")
    feature.update({
        "geometry_profile": PROFILE, "truncation_relation": copy.deepcopy(RELATION),
        "vector": vector, "computed_semantic": computed, "reason": reason,
    })
    feature["semantic"] = old_feature["semantic"]
    for mirror in (one(semantic["entries"]), one(band["expert_entries"])):
        for key in ("status", "geometry_profile", "truncation_relation", "vector", "reason", "computed_semantic", "source"):
            mirror[key] = copy.deepcopy(feature[key])
    csv_fields, csv_rows = read_csv(paths["semantic_csv"])
    ledger_fields, ledger_rows = read_csv(paths["ledger"])
    next_revision = START_REVISION + 1
    change_id = f"{ENTRY}-r{next_revision}"
    export_revision = max([item.get("source_export_revision", 0) for item in library["version_control"]["history"] if item.get("source_sample") == ENTRY] or [0]) + 1
    review = {
        "reviewer": "", "rationale": "Repair 067 F008 derived fields using the current card model: F005 Dickite long member truncates the F003 alunite short member, producing a local CR shoulder. Preserve F003.truncated_by_uid=F005; do not create parent/component ownership or an independent reflectance peak.",
        "confidence": "not_assessed", "evidence_refs": ["feature:F003", "feature:F005", "feature:F008", "record:" + feature["source"]["record"]],
        "reviewed_at": args.applied_at,
    }
    for row in (one(csv_rows), one(ledger_rows)):
        row["status"] = "ok"
        row["reason"] = reason
        row["computed_semantic"] = computed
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
    text = replace_row(text, "F008", {5: computed_cell(computed), 6: geometry + details_html(feature)})
    expected = copy.deepcopy(before_visible)
    expected["F008"][5] = computed
    expected["F008"][6] = geometry + " ".join(html.unescape(re.sub(r"<[^>]+>", "", details_html(feature))).split())
    after_visible = {row["uid"]: [" ".join(cell.split()) for cell in row["cells"]] for row in visible_rows(text)}
    if after_visible != expected:
        raise ValueError("F008 card visible mismatch")
    handles = json_variable(original_card, "HANDLES")
    if (handles["F008"].get("L"), handles["F008"].get("R")) != (1.418, 1.44) or "bp" in handles["F008"]:
        raise ValueError("F008 handles changed or acquired a peak center")
    text = replace_baseline_variable(text, "ENDPOINT_CAPABILITIES", endpoint_capabilities(sample, handles))
    if json_variable(text, "SPECTRA") != json_variable(original_card, "SPECTRA"):
        raise ValueError("F008 spectra changed")
    baseline = review_baseline(sample, ledger_rows, text, change_id, {"verdict": "corrected", **review}, source_export_revision=export_revision)
    text = replace_baseline_variable(text, "REVIEW_BASELINE", baseline)
    surface_before = {name: sha(path) for name, path in paths.items() if name != "journal"}
    content_before = {name: data["version_control"]["history"][-1]["new_sha256"] for name, data in (("library", library), ("band", band), ("semantic", semantic))}
    content_after = {name: content_sha256(data) for name, data in (("library", library), ("band", band), ("semantic", semantic))}
    keys = ("status", "reason", "vector", "computed_semantic", "geometry_profile", "truncation_relation")
    status_change = {"F008": {"before": {key: old_feature.get(key) for key in keys}, "after": {key: feature.get(key) for key in keys}}}
    provenance = {
        "F008": {
            "axis": axis_path.name, "axis_sha256": AXIS_SHA,
            "record": str(record_path.relative_to(base)).replace("\\", "/"), "record_sha256": RECORD_SHA,
            "geometry_algorithm": PROFILE, "continuum_method": vector["continuum_method"],
            "truncation_relation": copy.deepcopy(RELATION),
            "independent_reflectance_peak_implied": False, "secondary_absorption_center_implied": False,
        }
    }
    change_details = {
        "effective_operation": "truncated_doublet_shoulder_derived_field_repair",
        "status_changes": status_change, "source_provenance": provenance,
        "mechanism_model_id": "alunite_dickite_truncated_doublet_shoulder",
        "mechanism_links": [
            {"from": ["F005"], "to": ["F003"], "type": "dickite_long_member_truncates_alunite_short_member", "basis": "current_card_truncated_by_uid_and_user_adjudication", "support_effect": "mechanistic_coherence"},
            {"from": ["F003", "F005"], "to": ["F008"], "type": "truncation_produces_local_CR_shoulder_morphology", "basis": "expert_given_user_2026-12-29", "support_effect": "mechanistic_coherence"},
        ],
        "parent_component_relation_implied": False, "scientific_model_reopened": False,
        "physical_absence_proven": False, "mechanism_independently_proven": False,
        "source_sentences_changed": False,
    }
    previous_change = library["version_control"]["history"][-1]["change_id"]
    for name, data in (("library", library), ("band", band), ("semantic", semantic)):
        vc = data["version_control"]
        vc["revision"] = next_revision
        vc["previous_sha256"] = content_before[name]
        vc["previous_change_id"] = previous_change
        vc["history"].append({
            "change_id": change_id, "revision": next_revision, "previous_change_id": previous_change,
            "applied_at": args.applied_at, "operation": "truncated_doublet_shoulder_derived_field_repair",
            "revert_of": None, "verdict": "corrected", "review": copy.deepcopy(review),
            "source_sample": ENTRY, "source_export_revision": export_revision,
            "source_change_id": "alunite-dickite-f008-truncation-20261229", "source_export_sha256": export_payload_sha256(change_details),
            "previous_sha256": content_before[name], "new_sha256": content_after[name],
            "sha256_scope": "json_content_excluding_version_control", "journal_event_id": change_id,
            "changes": {"status_changes": ["F008"]}, "change_details": copy.deepcopy(change_details),
        })
    surface_values = {
        "library": dumps(library), "band": dumps(band), "semantic": dumps(semantic),
        "semantic_csv": write_csv(csv_fields, csv_rows), "ledger": write_csv(ledger_fields, ledger_rows),
        "groups": paths["groups"].read_text(encoding="utf-8"), "group_meta": paths["group_meta"].read_text(encoding="utf-8"),
        "calibration": paths["calibration"].read_text(encoding="utf-8"), "index_readonly": paths["index"].read_text(encoding="utf-8"), "card": text,
    }
    surface_after = {name: hashlib.sha256(value.encode("utf-8")).hexdigest() for name, value in surface_values.items()}
    previous_event = journal["events"][-1]
    base_source_ids = [item["change_id"] for item in library["version_control"]["history"] if item.get("source_sample") == ENTRY and item["change_id"] != change_id]
    event = {
        "format": 1, "event_type": "adjudication", "operation": "truncated_doublet_shoulder_derived_field_repair",
        "revert_of": None, "event_id": change_id, "revision": len(journal["events"]) + 1,
        "parent_event_id": previous_event["event_id"], "previous_event_sha256": previous_event["event_sha256"],
        "sample": ENTRY, "verdict": "corrected", "review": copy.deepcopy(review), "applied_at": args.applied_at,
        "source_export": {"schema_version": 3, "revision": export_revision, "change_id": "alunite-dickite-f008-truncation-20261229", "sha256": export_payload_sha256(change_details)},
        "base": {
            "source_change_id": base_source_ids[-1] if base_source_ids else None, "sample_sha256": sample_sha256(sample_before),
            "card_payload_sha256": card_payload_sha256(original_card), "core_content_sha256": content_before,
        },
        "changes": {
            **copy.deepcopy(change_details),
            "feature_snapshots": {"F008": {"before": old_feature, "after": copy.deepcopy(feature)}},
            "mirror_snapshots": {"F008": {
                "before": {
                    "semantic": copy.deepcopy(one(json.loads(paths["semantic"].read_text(encoding="utf-8"))["entries"])),
                    "band": copy.deepcopy(one(json.loads(paths["band"].read_text(encoding="utf-8"))["expert_entries"])),
                },
                "after": {"semantic": copy.deepcopy(one(semantic["entries"])), "band": copy.deepcopy(one(band["expert_entries"]))},
            }},
            "cluster_snapshots": [],
        },
        "surface_sha256_before": surface_before, "surface_sha256_after": surface_after,
    }
    event["event_sha256"] = event_sha256(event)
    journal["events"].append(event)
    journal["revision"] = len(journal["events"])
    journal["previous_event_sha256"] = event["event_sha256"]
    if sentences_before != [item["sentences"] for item in library["samples"]]:
        raise ValueError("source sentences changed")
    for item in library["samples"]:
        for current in item["features"]:
            if (item["entry"], current["uid"]) != (ENTRY, "F008") and current != features_before[(item["entry"], current["uid"])]:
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
    plan_input = {"schema": "alunite-dickite-f008-truncation-plan/1.0", "applied_at": args.applied_at, "change_id": change_id, "sha256_before": before_hashes, "sha256_after": after_hashes}
    plan_id = hashlib.sha256(json.dumps(plan_input, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
    if args.expect_plan and args.expect_plan != plan_id:
        raise ValueError(f"plan mismatch: expected {args.expect_plan}, computed {plan_id}")
    report = {
        "schema": "alunite-dickite-f008-truncation-repair/1.0", "mode": "applied" if args.apply else "dry-run",
        "plan_id": plan_id, "change_id": change_id, "applied_at": args.applied_at,
        "geometry_profile": PROFILE, "truncation_relation": RELATION, "vector": vector,
        "computed_semantic": computed, "scientific_model_reopened": False,
        "parent_component_relation_implied": False, "independent_reflectance_peak_implied": False,
        "secondary_absorption_center_implied": False, "physical_absence_proven": False,
        "source_sentences_changed": False, "non_target_features_changed": 0,
        "sha256_before": before_hashes, "sha256_after": after_hashes,
    }
    if args.apply:
        atomic_write_many(writes)
        if {name: sha(path) for name, path in paths.items()} != after_hashes:
            raise ValueError("post-write hash mismatch")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"mode": report["mode"], "plan_id": plan_id, "change_id": change_id, "cr_morphology_max_pos": vector["cr_morphology_max_pos"], "cr_morphology_prominence": vector["cr_morphology_prominence"], "raw_monotonic_fraction": vector["raw_monotonic_fraction"], "raw_max_at_endpoint": vector["raw_max_at_endpoint"]}, ensure_ascii=False, indent=2))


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
