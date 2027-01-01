#!/usr/bin/env python3
"""Adjudicated F009 endpoint-linear peak geometry and mechanism-link writeback."""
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
from B033_geometry import nearest, numeric_values, peak_geometry_endpoint_cr
from embed_feature_fingerprints import details_html
from import_verdict import content_sha256, replace_baseline_variable, validate_version_history_chain, write_csv
from normalize_feature_semantic_tables import CELL_RE, visible_rows

ENTRY = "Chlorite+Muscovite CU93-65A"
CARD = "006_Chlorite+Muscovite_CU93-65A.html"
PROFILE = "fingerprint_endpoint_linear_CR_peak_v1"
MODEL_ID = "chlorite_fe_saturation_charge_transfer_peak"
START_REVISION = 1147
START_JOURNAL = 1146
AXIS_SHA = "a1069d2e9278924bd4ba90fa85ced99a10640a31d8de5ba95216c632021b323a"
RECORD_SHA = "4cecce522bbac975181f8ed1da504e51faa8d697626b398ecc8828ce9647d96c"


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
    features_before = {
        (item["entry"], feature["uid"]): copy.deepcopy(feature)
        for item in library["samples"] for feature in item["features"]
    }
    sentences_before = copy.deepcopy([item["sentences"] for item in library["samples"]])
    feature = next(feature for feature in sample["features"] if feature["uid"] == "F009")
    if feature.get("feature_type") != "peak" or feature.get("status") != "ok" or feature.get("vector"):
        raise ValueError("F009 starting state mismatch")
    if feature.get("computed_semantic") != "geometry_unresolved":
        raise ValueError("F009 computed-semantic baseline mismatch")
    part = feature["spectral_fingerprint"]["parts"]
    if len(part) != 1 or (part[0].get("left"), part[0].get("right")) != (0.47, 0.73):
        raise ValueError("F009 fingerprint baseline mismatch")
    part = part[0]
    base = args.usgs.resolve() / "ASCIIdata" / "ASCIIdata_splib07a"
    axis_path = base / "splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt"
    records = [path for path in base.rglob(feature["source"]["record"]) if "errorbars" not in path.parts]
    if len(records) != 1:
        raise ValueError("F009 official record missing or ambiguous")
    record_path = records[0]
    if sha(axis_path) != AXIS_SHA or sha(record_path) != RECORD_SHA:
        raise ValueError("F009 official source hash mismatch")
    x = numeric_values(axis_path)
    y = numeric_values(record_path)
    valid = np.isfinite(x) & np.isfinite(y) & (np.asarray(y) > -1e30)
    x = list(np.asarray(x)[valid])
    y = list(np.asarray(y)[valid])
    vector = peak_geometry_endpoint_cr(x, y, feature["wavelength"], part["left"], part["right"])
    vector["fingerprint_interval"] = [x[nearest(x, part["left"])], x[nearest(x, part["right"])]]
    if vector["cr_at_endpoint"] or vector["prominence"] <= 0:
        raise ValueError("F009 endpoint-linear peak is not resolved")
    if abs(vector["peak_pos"] - feature["wavelength"]) > 0.03:
        raise ValueError("F009 peak position exceeds adjudicated tolerance")
    reason = "user_created; fingerprint endpoint-linear CR peak geometry validated on official ASDNG record"
    computed = (
        f"a reflectance peak with CR maximum at {vector['peak_pos']:.4f} µm "
        f"(prominence={vector['prominence']:.3f}, half-prominence width={vector['width']:.3f} µm; "
        "straight continuum between raw fingerprint endpoints)"
    )
    feature.update({
        "geometry_profile": PROFILE, "vector": vector, "reason": reason,
        "computed_semantic": computed,
    })
    semantic_feature = one(semantic["entries"], "F009")
    band_feature = one(band["expert_entries"], "F009")
    for mirror in (semantic_feature, band_feature):
        for key in ("status", "geometry_profile", "vector", "reason", "computed_semantic", "source"):
            mirror[key] = copy.deepcopy(feature[key])
    csv_fields, csv_rows = read_csv(paths["semantic_csv"])
    ledger_fields, ledger_rows = read_csv(paths["ledger"])
    next_revision = START_REVISION + 1
    change_id = f"{ENTRY}-r{next_revision}"
    export_revision = max([
        item.get("source_export_revision", 0) for item in library["version_control"]["history"]
        if item.get("source_sample") == ENTRY
    ] or [0]) + 1
    review = {
        "reviewer": "", "rationale": "User adjudication: F009 uses the straight continuum between raw fingerprint endpoints; the CR maximum defines the reflectance-peak center. The peak is linked mechanistically to F008 absorption saturation and Fe2+ charge-transfer UV-center/visible-wing absorption, without treating the link as independent causal proof.",
        "confidence": "not_assessed", "evidence_refs": ["feature:F008", "feature:F009", "record:" + feature["source"]["record"]],
        "reviewed_at": args.applied_at,
    }
    for row in (one(csv_rows, "F009"), one(ledger_rows, "F009")):
        row["status"] = "ok"
        row["reason"] = reason
        row["computed_semantic"] = computed
    target_csv = one(csv_rows, "F009")
    for key in ("prominence", "width", "left_half_width", "right_half_width", "half_width_ratio", "full_left", "full_right"):
        if key in target_csv and vector.get(key) is not None:
            target_csv[key] = str(vector[key])
    ledger = one(ledger_rows, "F009")
    ledger.update({
        "verdict": "corrected", "note": review["rationale"], "reviewed_at": args.applied_at,
        "review_confidence": "not_assessed", "review_evidence": ";".join(review["evidence_refs"]),
        "source_change_id": change_id, "source_export_revision": str(export_revision),
    })
    original_card = paths["card"].read_text(encoding="utf-8")
    text = original_card
    match = re.search(r'<tr data-fk="F009"[^>]*>.*?</tr>', text, re.S)
    if not match:
        raise ValueError("F009 card row missing")
    before_visible = {row["uid"]: [" ".join(cell.split()) for cell in row["cells"]] for row in visible_rows(text)}
    geometry = f"prominence={vector['prominence']:.3f} width={vector['width']:.3f}"
    text = replace_row(text, "F009", {
        5: computed_cell(computed), 6: geometry + details_html(feature),
    })
    after_visible = {row["uid"]: [" ".join(cell.split()) for cell in row["cells"]] for row in visible_rows(text)}
    expected = copy.deepcopy(before_visible)
    expected["F009"][5] = computed
    expected["F009"][6] = geometry + " ".join(html.unescape(re.sub(r"<[^>]+>", "", details_html(feature))).split())
    if after_visible != expected:
        raise ValueError("F009 card visible mismatch")
    handles = json_variable(original_card, "HANDLES")
    if (handles["F009"].get("L"), handles["F009"].get("R")) != (0.47, 0.73):
        raise ValueError("F009 HTML handles changed unexpectedly")
    handles["F009"]["bp"] = vector["peak_pos"]
    handles["F009"]["status"] = "ok"
    text = replace_baseline_variable(text, "HANDLES", handles)
    text = replace_baseline_variable(text, "ENDPOINT_CAPABILITIES", endpoint_capabilities(sample, handles))
    if json_variable(text, "SPECTRA") != json_variable(original_card, "SPECTRA"):
        raise ValueError("card spectra changed")
    baseline = review_baseline(
        sample, ledger_rows, text, change_id, {"verdict": "corrected", **review},
        source_export_revision=export_revision,
    )
    text = replace_baseline_variable(text, "REVIEW_BASELINE", baseline)
    surface_before = {}
    for name, path in paths.items():
        if name != "journal":
            surface_before[name] = sha(path)
    content_before = {
        name: data["version_control"]["history"][-1]["new_sha256"]
        for name, data in (("library", library), ("band", band), ("semantic", semantic))
    }
    content_after = {name: content_sha256(data) for name, data in (("library", library), ("band", band), ("semantic", semantic))}
    status_change = {"F009": {}}
    # Use identity lookup rather than relying on list position for the event baseline.
    old_feature = next(old for old in sample_before["features"] if old["uid"] == "F009")
    status_change["F009"]["before"] = {
        key: old_feature.get(key) for key in ("status", "reason", "vector", "computed_semantic", "geometry_profile")
    }
    status_change["F009"]["after"] = {
        key: feature.get(key) for key in ("status", "reason", "vector", "computed_semantic", "geometry_profile")
    }
    provenance = {
        "F009": {
            "axis": axis_path.name, "axis_sha256": AXIS_SHA,
            "record": str(record_path.relative_to(base)).replace("\\", "/"), "record_sha256": RECORD_SHA,
            "geometry_algorithm": PROFILE, "continuum_method": vector["continuum_method"],
            "center_tolerance": 0.03, "peak_center_rule": "argmax_CR_on_straight_line_between_raw_fingerprint_endpoints",
        }
    }
    change_details = {
        "effective_operation": "endpoint_peak_geometry_and_mechanism_adjudication",
        "status_changes": status_change, "source_provenance": provenance,
        "mechanism_model_id": MODEL_ID,
        "mechanism_links": [{"from": ["F008", "Fe2+_charge_transfer_UV_center_visible_wing"], "to": ["F009"], "type": "absorption_saturation_and_Fe2plus_charge_transfer_wing_shape_reflectance_peak", "basis": "expert_given_user_2026-12-29", "support_effect": "mechanistic_coherence"}],
        "mechanism_is_not_parent_component": True,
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
            "applied_at": args.applied_at, "operation": "endpoint_peak_geometry_and_mechanism_adjudication",
            "revert_of": None, "verdict": "corrected", "review": copy.deepcopy(review),
            "source_sample": ENTRY, "source_export_revision": export_revision,
            "source_change_id": "f009-endpoint-peak-20261229", "source_export_sha256": export_payload_sha256(change_details),
            "previous_sha256": content_before[name], "new_sha256": content_after[name],
            "sha256_scope": "json_content_excluding_version_control", "journal_event_id": change_id,
            "changes": {"status_changes": ["F009"]}, "change_details": copy.deepcopy(change_details),
        })
    surface_values = {
        "library": dumps(library), "band": dumps(band), "semantic": dumps(semantic),
        "semantic_csv": write_csv(csv_fields, csv_rows), "ledger": write_csv(ledger_fields, ledger_rows),
        "groups": paths["groups"].read_text(encoding="utf-8"),
        "group_meta": paths["group_meta"].read_text(encoding="utf-8"),
        "calibration": paths["calibration"].read_text(encoding="utf-8"),
        "index_readonly": paths["index"].read_text(encoding="utf-8"), "card": text,
    }
    surface_after = {name: hashlib.sha256(value.encode("utf-8")).hexdigest() for name, value in surface_values.items()}
    previous_event = journal["events"][-1]
    event = {
        "format": 1, "event_type": "adjudication", "operation": "endpoint_peak_geometry_and_mechanism_adjudication",
        "revert_of": None, "event_id": change_id, "revision": len(journal["events"]) + 1,
        "parent_event_id": previous_event["event_id"], "previous_event_sha256": previous_event["event_sha256"],
        "sample": ENTRY, "verdict": "corrected", "review": copy.deepcopy(review), "applied_at": args.applied_at,
        "source_export": {"schema_version": 3, "revision": export_revision, "change_id": "f009-endpoint-peak-20261229", "sha256": export_payload_sha256(change_details)},
        "base": {
            "source_change_id": "Chlorite+Muscovite CU93-65A-r1131", "sample_sha256": sample_sha256(sample_before),
            "card_payload_sha256": card_payload_sha256(original_card), "core_content_sha256": content_before,
        },
        "changes": {
            **copy.deepcopy(change_details),
            "feature_snapshots": {"F009": {"before": old_feature, "after": copy.deepcopy(feature)}},
            "mirror_snapshots": {"F009": {
                "before": {
                    "semantic": copy.deepcopy(one(json.loads(paths["semantic"].read_text(encoding="utf-8"))["entries"], "F009")),
                    "band": copy.deepcopy(one(json.loads(paths["band"].read_text(encoding="utf-8"))["expert_entries"], "F009")),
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
    if sentences_before != [item["sentences"] for item in library["samples"]]:
        raise ValueError("source sentences changed")
    for item in library["samples"]:
        for current in item["features"]:
            if (item["entry"], current["uid"]) != (ENTRY, "F009") and current != features_before[(item["entry"], current["uid"])]:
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
    plan_input = {"schema": "f009-endpoint-peak-plan/1.0", "applied_at": args.applied_at, "change_id": change_id, "sha256_before": before_hashes, "sha256_after": after_hashes}
    plan_id = hashlib.sha256(json.dumps(plan_input, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
    if args.expect_plan and args.expect_plan != plan_id:
        raise ValueError(f"plan mismatch: expected {args.expect_plan}, computed {plan_id}")
    report = {
        "schema": "f009-endpoint-peak-solidification/1.0", "mode": "applied" if args.apply else "dry-run",
        "plan_id": plan_id, "change_id": change_id, "applied_at": args.applied_at,
        "geometry_profile": PROFILE, "vector": vector, "computed_semantic": computed,
        "mechanism_model_id": MODEL_ID, "mechanism_links": change_details["mechanism_links"],
        "mechanism_independently_proven": False, "source_sentences_changed": False,
        "non_target_features_changed": 0, "sha256_before": before_hashes, "sha256_after": after_hashes,
    }
    if args.apply:
        atomic_write_many(writes)
        if {name: sha(path) for name, path in paths.items()} != after_hashes:
            raise ValueError("post-write hash mismatch")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"mode": report["mode"], "plan_id": plan_id, "change_id": change_id, "peak_pos": vector["peak_pos"], "prominence": vector["prominence"], "width": vector["width"]}, ensure_ascii=False, indent=2))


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
