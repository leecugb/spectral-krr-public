#!/usr/bin/env python3
"""Versioned CU93-5C raw slope-break superposition adjudication writeback."""
import argparse
import copy
import hashlib
import html
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
from adjudication_common import card_payload_sha256, endpoint_capabilities, event_sha256, export_payload_sha256, json_variable, review_baseline, sample_sha256, validate_journal
from apply_B003_reaudit import computed_cell, replace_row, semantic_cell
from apply_B030_reaudit import sha
from atomic_writes import atomic_write_many, writer_lock
from B033_geometry import numeric_values
from embed_feature_fingerprints import details_html
from import_verdict import content_sha256, replace_baseline_variable, validate_version_history_chain, write_csv
from normalize_feature_semantic_tables import visible_rows
import slope_break_reasoning as SBR
import card_mechanism_synthesis as CMS

ENTRY = "Kaol+Musc_intimate CU93-5C"
CARD = "011_Kaol+Musc_intimate_CU93-5C.html"
PROFILE = SBR.PROFILE
MODEL_ID = "kaolinite_muscovite_slope_break_superposition"
START_REVISION = 1151
START_JOURNAL = 1150
AXIS_SHA = "a1069d2e9278924bd4ba90fa85ced99a10640a31d8de5ba95216c632021b323a"
RECORD_SHA = "b74fa59ab27c89cbe759e024807d85789e4e88c4afb9339ee1b673012a2ba7c2"
TARGETS = ("F004", "F005")
COMMON = {
    "relation_type": "absorption_band_superposition_slope_break",
    "raw_wing_direction": "falling", "expected_slope_change": "right_abs_slope_increase",
    "flank_windows_um": [0.005, 0.01, 0.015, 0.02, 0.025, 0.03],
    "representative_flank_window_um": 0.01, "min_qualified_windows": 2,
    "superposition_component_attribution": "kaolinite",
    "main_superposed_component_attribution": "muscovite",
    "evidence_role": "direct_raw_spectral_morphology_of_absorption_band_superposition",
    "absolute_weakening_proven": False, "crystallinity_evaluated": False,
}
RELATIONS = {
    "F004": dict(COMMON, shoulder_uid="F004", breakpoint_um=2.17, parent_uid="F001",
                 parent_center_um=2.2060001, parent_role="existing_2p2um_composite_main_band",
                 parent_geometry_source="current_card_F001_and_official_same_record",
                 local_cr_morphology_extremum_um=2.1589999),
    "F005": dict(COMMON, shoulder_uid="F005", breakpoint_um=1.40, parent_uid=None,
                 parent_center_um=1.413, parent_role="same_record_1p4um_composite_main_band_without_feature_uid",
                 parent_geometry_source="official_same_record_free_detection_no_new_uid",
                 local_cr_morphology_extremum_um=1.387),
}


def dumps(value):
    return json.dumps(value, ensure_ascii=False, indent=1) + "\n"


def read_csv(path):
    import csv
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        return reader.fieldnames, list(reader)


def one(rows, uid):
    matches = [row for row in rows if row.get("entry") == ENTRY and row.get("uid") == uid]
    if len(matches) != 1:
        raise ValueError(f"identity missing or ambiguous: {uid}")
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
        if data["version_control"]["revision"] != START_REVISION:
            raise ValueError(f"unsynchronized revision: {name}")
    validate_journal(journal)
    sample = next(sample for sample in library["samples"] if sample["entry"] == ENTRY)
    sample_before = copy.deepcopy(sample)
    features_before = {(item["entry"], feature["uid"]): copy.deepcopy(feature) for item in library["samples"] for feature in item["features"]}
    sentences_before = copy.deepcopy([item["sentences"] for item in library["samples"]])
    features = {feature["uid"]: feature for feature in sample["features"]}
    if len(features) != 5:
        raise ValueError("CU93-5C feature-count baseline changed")
    original_vectors = {}
    for uid in TARGETS:
        feature = features[uid]
        if feature.get("status") != "ok" or feature.get("slope_break_relation") or feature.get("slope_break_vector"):
            raise ValueError(f"{uid} starting state mismatch")
        original_vectors[uid] = copy.deepcopy(feature.get("vector"))
        feature["geometry_profile"] = PROFILE
        feature["slope_break_relation"] = copy.deepcopy(RELATIONS[uid])
    source = features["F004"]["source"]
    base = args.usgs.resolve() / "ASCIIdata" / "ASCIIdata_splib07a"
    axis_path = base / "splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt"
    records = [path for path in base.rglob(source["record"]) if "errorbars" not in path.parts]
    if len(records) != 1 or sha(axis_path) != AXIS_SHA or sha(records[0]) != RECORD_SHA:
        raise ValueError("official source or hash mismatch")
    x, y = numeric_values(axis_path), numeric_values(records[0])
    curves = {source["record"]: {"sensor": "ASDNG", "measurement": "AREF", "x": x, "y": y}}
    computed = {}
    vectors = {}
    evaluations = {}
    for uid in TARGETS:
        feature = features[uid]
        evaluation = SBR.evaluate_feature(sample, feature, curves)
        if evaluation["state"] != "slope_break_superposition_observation_available_for_review":
            raise ValueError(f"{uid} slope-break geometry unresolved")
        vector = evaluation["representative_vector"]
        if vector["breakpoint_um"] != RELATIONS[uid]["breakpoint_um"]:
            raise ValueError(f"{uid} breakpoint changed")
        feature["slope_break_vector"] = copy.deepcopy(vector)
        feature["modifiers"] = list(dict.fromkeys((feature.get("modifiers") or []) + ["shoulder", "slope_break"]))
        feature["shape_notes"] = list(dict.fromkeys((feature.get("shape_notes") or []) + ["slope_break", "absorption_superposition", "raw_wing_superposition_morphology"]))
        feature["diagnostic_cautions"] = list(dict.fromkeys((feature.get("diagnostic_cautions") or []) + ["composite_main_denominator", "slope_break_not_unique_phase_identity", "crystallinity_not_evaluated"]))
        region = "2.2" if uid == "F004" else "1.4"
        feature["semantic"] = (
            f"kaolinite shoulder absorption superimposed on the {region} µm kaolinite–muscovite composite main band; "
            f"the raw slope break at {vector['breakpoint_um']:.2f} µm is direct spectral-morphology evidence of absorption-band superposition "
            "[attribution: kaolinite]"
        )
        text = (
            f"raw slope break at {vector['breakpoint_um']:.4f} µm "
            f"(left slope={vector['left_slope_per_um']:.3f}, right slope={vector['right_slope_per_um']:.3f} per µm "
            f"at ±{vector['representative_flank_window_um']:.3f} µm; {vector['qualified_window_count']} qualified flank windows; "
            "direct absorption-superposition morphology; local CR extremum="
            f"{vector['local_cr_morphology_extremum_um']:.4f} µm is secondary)"
        )
        feature["computed_semantic"] = text
        feature["reason"] = "user_created; expert-declared raw slope-break and absorption-superposition geometry validated on official ASDNG record"
        if feature.get("vector") != original_vectors[uid]:
            raise ValueError(f"{uid} secondary CR vector changed")
        computed[uid], vectors[uid], evaluations[uid] = text, vector, evaluation
    next_revision = START_REVISION + 1
    change_id = f"{ENTRY}-r{next_revision}"
    export_revision = max([item.get("source_export_revision", 0) for item in library["version_control"]["history"] if item.get("source_sample") == ENTRY] or [0]) + 1
    review = {
        "reviewer": "",
        "rationale": "User adjudication: F004/F005 are kaolinite shoulder absorptions superimposed on composite main bands. The 2.17 and 1.40 µm raw slope breaks are direct spectral-morphology evidence of absorption-band superposition; 2.159 and 1.387 µm local CR extrema and small residual CR depths are secondary. Muscovite strengthening of composite main bands reduces relative kaolinite-shoulder appearance without proving halloysite identity, structural crystallinity or absolute weakening.",
        "confidence": "not_assessed",
        "evidence_refs": ["feature:F001", "feature:F004", "feature:F005", "record:" + source["record"]],
        "reviewed_at": args.applied_at,
    }
    semantic_features = {uid: one(semantic["entries"], uid) for uid in TARGETS}
    band_features = {uid: one(band["expert_entries"], uid) for uid in TARGETS}
    mirror_before = {uid: {"semantic": copy.deepcopy(semantic_features[uid]), "band": copy.deepcopy(band_features[uid])} for uid in TARGETS}
    mirror_keys = ("status", "geometry_profile", "slope_break_relation", "slope_break_vector", "vector", "reason", "computed_semantic", "semantic", "modifiers", "shape_notes", "diagnostic_cautions", "source")
    for uid in TARGETS:
        for mirror in (semantic_features[uid], band_features[uid]):
            for key in mirror_keys:
                mirror[key] = copy.deepcopy(features[uid].get(key))
    csv_fields, csv_rows = read_csv(paths["semantic_csv"])
    ledger_fields, ledger_rows = read_csv(paths["ledger"])
    for uid in TARGETS:
        for row in (one(csv_rows, uid), one(ledger_rows, uid)):
            row["status"] = "ok"
            row["reason"] = features[uid]["reason"]
            row["computed_semantic"] = computed[uid]
            if "semantic" in row:
                row["semantic"] = features[uid]["semantic"]
            if "expert_semantic" in row:
                row["expert_semantic"] = features[uid]["semantic"]
        ledger = one(ledger_rows, uid)
        ledger.update({"verdict": "corrected", "note": review["rationale"], "reviewed_at": args.applied_at,
                       "review_confidence": "not_assessed", "review_evidence": ";".join(review["evidence_refs"]),
                       "source_change_id": change_id, "source_export_revision": str(export_revision)})
    original_card = paths["card"].read_text(encoding="utf-8")
    text = original_card
    before_visible = {row["uid"]: [" ".join(cell.split()) for cell in row["cells"]] for row in visible_rows(text)}
    for uid in TARGETS:
        vector = vectors[uid]
        geometry = (f"slope_break={vector['breakpoint_um']:.4f} left={vector['left_slope_per_um']:.3f} "
                    f"right={vector['right_slope_per_um']:.3f} (±{vector['representative_flank_window_um']:.3f} µm)")
        row_match = re.search(r'<tr data-fk="' + uid + r'"[^>]*>.*?</tr>', text, re.S)
        badge_match = re.search(r'<span class="semantic-badges">(.*?)</span>', row_match.group(0), re.S)
        badges = badge_match.group(1) if badge_match else ""
        text = replace_row(text, uid, {4: semantic_cell(features[uid], badges), 5: computed_cell(computed[uid]), 6: geometry + details_html(features[uid])})
    after_visible = {row["uid"]: [" ".join(cell.split()) for cell in row["cells"]] for row in visible_rows(text)}
    for uid in before_visible:
        if uid not in TARGETS and before_visible[uid] != after_visible[uid]:
            raise ValueError(f"non-target card row changed: {uid}")
    handles = json_variable(original_card, "HANDLES")
    for uid in TARGETS:
        if handles[uid].get("bp") != features[uid]["wavelength"]:
            raise ValueError(f"{uid} CR bp baseline changed")
        handles[uid]["slope_break"] = vectors[uid]["breakpoint_um"]
        handles[uid]["geometry_profile"] = PROFILE
        handles[uid]["draggable"] = False
    if set(handles) != set(json_variable(original_card, "HANDLES")):
        raise ValueError("new handle UID created")
    text = replace_baseline_variable(text, "HANDLES", handles)
    text = replace_baseline_variable(text, "ENDPOINT_CAPABILITIES", endpoint_capabilities(sample, handles))
    if json_variable(text, "SPECTRA") != json_variable(original_card, "SPECTRA"):
        raise ValueError("card spectra changed")
    baseline = review_baseline(sample, ledger_rows, text, change_id, {"verdict": "corrected", **review}, source_export_revision=export_revision)
    text = replace_baseline_variable(text, "REVIEW_BASELINE", baseline)
    surface_before = {name: sha(path) for name, path in paths.items() if name != "journal"}
    content_before = {name: data["version_control"]["history"][-1]["new_sha256"] for name, data in (("library", library), ("band", band), ("semantic", semantic))}
    content_after = {name: content_sha256(data) for name, data in (("library", library), ("band", band), ("semantic", semantic))}
    status_changes = {}
    snapshots = {}
    for uid in TARGETS:
        old = next(item for item in sample_before["features"] if item["uid"] == uid)
        keys = ("status", "reason", "computed_semantic", "geometry_profile", "slope_break_relation", "slope_break_vector", "semantic", "modifiers", "shape_notes")
        status_changes[uid] = {"before": {key: old.get(key) for key in keys}, "after": {key: features[uid].get(key) for key in keys}}
        snapshots[uid] = {"before": old, "after": copy.deepcopy(features[uid])}
    links = copy.deepcopy(CMS.CURATED_MODELS[ENTRY]["mechanism_links"])
    change_details = {
        "effective_operation": "raw_slope_break_superposition_adjudication",
        "status_changes": status_changes,
        "source_provenance": {uid: {"axis": axis_path.name, "axis_sha256": AXIS_SHA,
                                    "record": str(records[0].relative_to(base)).replace("\\", "/"), "record_sha256": RECORD_SHA,
                                    "geometry_algorithm": PROFILE, "breakpoint_um": vectors[uid]["breakpoint_um"],
                                    "representative_flank_window_um": 0.01} for uid in TARGETS},
        "mechanism_model_id": MODEL_ID, "mechanism_links": links,
        "slope_break_is_direct_superposition_morphology": True,
        "CR_extrema_and_residual_depths_are_secondary": True,
        "mechanism_is_not_parent_component": True, "new_1p4_parent_uid_created": False,
        "mechanism_independently_proven": False, "source_sentences_changed": False,
    }
    previous_change = library["version_control"]["history"][-1]["change_id"]
    for name, data in (("library", library), ("band", band), ("semantic", semantic)):
        vc = data["version_control"]
        vc["revision"] = next_revision
        vc["previous_sha256"] = content_before[name]
        vc["previous_change_id"] = previous_change
        vc["history"].append({
            "change_id": change_id, "revision": next_revision, "previous_change_id": previous_change,
            "applied_at": args.applied_at, "operation": "raw_slope_break_superposition_adjudication",
            "revert_of": None, "verdict": "corrected", "review": copy.deepcopy(review),
            "source_sample": ENTRY, "source_export_revision": export_revision,
            "source_change_id": "slope-break-superposition-20261230", "source_export_sha256": export_payload_sha256(change_details),
            "previous_sha256": content_before[name], "new_sha256": content_after[name],
            "sha256_scope": "json_content_excluding_version_control", "journal_event_id": change_id,
            "changes": {"status_changes": list(TARGETS)}, "change_details": copy.deepcopy(change_details),
        })
    surface_values = {
        "library": dumps(library), "band": dumps(band), "semantic": dumps(semantic),
        "semantic_csv": write_csv(csv_fields, csv_rows), "ledger": write_csv(ledger_fields, ledger_rows),
        "groups": paths["groups"].read_text(encoding="utf-8"), "group_meta": paths["group_meta"].read_text(encoding="utf-8"),
        "calibration": paths["calibration"].read_text(encoding="utf-8"), "index_readonly": paths["index"].read_text(encoding="utf-8"), "card": text,
    }
    surface_after = {name: hashlib.sha256(value.encode("utf-8")).hexdigest() for name, value in surface_values.items()}
    previous_event = journal["events"][-1]
    sample_history = [item for item in sample_before.get("version_control", {}).get("history", [])]
    base_sample_change = next((item["change_id"] for item in reversed(library["version_control"]["history"][:-1]) if item.get("source_sample") == ENTRY), None)
    event = {
        "format": 1, "event_type": "adjudication", "operation": "raw_slope_break_superposition_adjudication",
        "revert_of": None, "event_id": change_id, "revision": len(journal["events"]) + 1,
        "parent_event_id": previous_event["event_id"], "previous_event_sha256": previous_event["event_sha256"],
        "sample": ENTRY, "verdict": "corrected", "review": copy.deepcopy(review), "applied_at": args.applied_at,
        "source_export": {"schema_version": 3, "revision": export_revision, "change_id": "slope-break-superposition-20261230", "sha256": export_payload_sha256(change_details)},
        "base": {"source_change_id": base_sample_change, "sample_sha256": sample_sha256(sample_before),
                 "card_payload_sha256": card_payload_sha256(original_card), "core_content_sha256": content_before},
        "changes": {**copy.deepcopy(change_details), "feature_snapshots": snapshots,
                    "mirror_snapshots": {uid: {"before": mirror_before[uid], "after": {"semantic": copy.deepcopy(semantic_features[uid]), "band": copy.deepcopy(band_features[uid])}} for uid in TARGETS},
                    "cluster_snapshots": []},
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
            if (item["entry"], current["uid"]) not in {(ENTRY, uid) for uid in TARGETS} and current != features_before[(item["entry"], current["uid"])]:
                raise ValueError("non-target feature changed")
    for name, data in (("library", library), ("band", band), ("semantic", semantic)):
        validate_version_history_chain(data, name)
    validate_journal(journal)
    writes = {paths["library"]: dumps(library), paths["band"]: dumps(band), paths["semantic"]: dumps(semantic),
              paths["semantic_csv"]: write_csv(csv_fields, csv_rows), paths["ledger"]: write_csv(ledger_fields, ledger_rows),
              paths["card"]: text, paths["journal"]: dumps(journal)}
    before_hashes = {name: sha(path) for name, path in paths.items()}
    after_hashes = dict(before_hashes)
    for name, path in paths.items():
        if path in writes:
            after_hashes[name] = hashlib.sha256(writes[path].encode("utf-8")).hexdigest()
    plan_input = {"schema": "slope-break-superposition-plan/1.0", "applied_at": args.applied_at, "change_id": change_id,
                  "sha256_before": before_hashes, "sha256_after": after_hashes}
    plan_id = hashlib.sha256(json.dumps(plan_input, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
    if args.expect_plan and args.expect_plan != plan_id:
        raise ValueError(f"plan mismatch: expected {args.expect_plan}, computed {plan_id}")
    report = {"schema": "slope-break-superposition-solidification/1.0", "mode": "applied" if args.apply else "dry-run",
              "plan_id": plan_id, "change_id": change_id, "applied_at": args.applied_at,
              "geometry_profile": PROFILE, "vectors": vectors, "computed_semantic": computed,
              "mechanism_model_id": MODEL_ID, "mechanism_links": links,
              "mechanism_independently_proven": False, "source_sentences_changed": False,
              "new_1p4_parent_uid_created": False, "non_target_features_changed": 0,
              "sha256_before": before_hashes, "sha256_after": after_hashes}
    if args.apply:
        atomic_write_many(writes)
        if {name: sha(path) for name, path in paths.items()} != after_hashes:
            raise ValueError("post-write hash mismatch")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"mode": report["mode"], "plan_id": plan_id, "change_id": change_id,
                      "vectors": vectors, "new_1p4_parent_uid_created": False}, ensure_ascii=False, indent=2))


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
