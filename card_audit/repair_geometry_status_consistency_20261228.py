#!/usr/bin/env python3
"""Repair three adjudicated geometry-status inconsistencies with versioned writeback.

This is an exact, fail-closed correction for card 017 F001/F002 and AMX4 F005.
It is not a batch reinterpretation of other geometry_unresolved features.
"""
import argparse
import collections
import copy
import csv
import hashlib
import html
import io
import json
import re
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from apply_001_holistic_model import recompute_cluster
from apply_B003_reaudit import computed_cell, replace_row, semantic_cell
from apply_B030_reaudit import risk_cell, risk_distribution, sha
from atomic_writes import atomic_write_many, writer_lock
from adjudication_common import (
    card_payload_sha256, endpoint_capabilities, event_sha256,
    export_payload_sha256, json_variable, review_baseline, sample_sha256,
    validate_journal,
)
from B033_geometry import band_geometry, numeric_values
from embed_feature_fingerprints import details_html
from import_verdict import (
    content_sha256, mirror_maps, replace_baseline_variable,
    validate_version_history_chain, write_csv,
)
from normalize_feature_semantic_tables import CELL_RE, visible_rows

COMPOSITE_ENTRY = "Muscov+Jaros CU93-314 coating"
BAND_ENTRY = "alunite.5+MuscCU91-250A AMX4"
COMPOSITE_CARD = "017_Muscov+Jaros_CU93-314_coating.html"
BAND_CARD = "003_alunite.5+MuscCU91-250A_AMX4.html"
COMPOSITE_STATUS = "composite_member_resolved"
COMPOSITE_REASON = (
    "resolved member of composite doublet F003; parent-shared geometry is resolved; "
    "independent own-band scalar geometry is not applicable"
)
EXPECTED_RECORD_SHA = "160ba16e5e3a8c2e854edbb8016475259b0f6ae92d539279bced30d3ddcc7616"
EXPECTED_AXIS_SHA = "a1069d2e9278924bd4ba90fa85ced99a10640a31d8de5ba95216c632021b323a"
EXPECTED_REVISION = 1135
EXPECTED_JOURNAL_REVISION = 1134


def dumps(value):
    return json.dumps(value, ensure_ascii=False, indent=1) + "\n"


def text_sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        return reader.fieldnames, list(reader)


def one(rows, entry, uid):
    matches = [row for row in rows if row.get("entry") == entry and row.get("uid") == uid]
    if len(matches) != 1:
        raise ValueError(f"identity is missing or ambiguous: {entry} {uid}")
    return matches[0]


def refresh_semantic_stats(semantic):
    entries = semantic["entries"]
    stats = semantic["meta"]["stats"]
    stats["total"] = len(entries)
    stats["status"] = dict(collections.Counter(feature["status"] for feature in entries))
    stats["feature_types_ok"] = dict(collections.Counter(
        feature["feature_type"] for feature in entries if feature["status"] == "ok"
    ))
    stats["feature_types_all"] = dict(collections.Counter(feature["feature_type"] for feature in entries))
    stats["ok"] = sum(feature["status"] == "ok" for feature in entries)
    stats["with_modifiers"] = sum(bool(feature.get("modifiers")) for feature in entries)
    stats["negative"] = sum(feature.get("polarity") == "absent" for feature in entries)


def refresh_group_meta(group_meta, groups, semantic):
    input_rows = [
        feature for feature in semantic["entries"]
        if feature["status"] == "ok" and feature["feature_type"] == "band"
        and feature.get("polarity") == "present"
    ]
    group_meta["groups"] = len(groups)
    group_meta["features"] = sum(len(group["features"]) for group in groups.values())
    group_meta["input_rows"] = len(input_rows)
    group_meta["spectral_domains"] = dict(collections.Counter(
        feature["spectral_domain"] for feature in input_rows
    ))


def update_index(text, card_name, ledger_rows, entry):
    marker = f'href="{card_name}"'
    position = text.find(marker)
    row_start = text.rfind("<tr>", 0, position)
    row_end = text.find("</tr>", position)
    if position < 0 or row_start < 0 or row_end < 0:
        raise ValueError(f"index row not found: {card_name}")
    cells = text[row_start:row_end].split("</td>")
    cells[4] = "<td>" + risk_cell(ledger_rows, entry)
    text = text[:row_start] + "</td>".join(cells) + text[row_end:]
    risks = risk_distribution(ledger_rows)
    text, count = re.subn(
        r"(<p>风险分布（机器自检）：).*?(</p>)",
        lambda match: match.group(1) + str(risks) + match.group(2), text, count=1,
    )
    if count != 1:
        raise ValueError("global risk summary not found")
    return text


def update_card(text, sample, target_uids, ledger_rows, change_id, review, export_revision, *, band_vector=False):
    original = text
    spectra_before = json_variable(original, "SPECTRA")
    bounds_before = json_variable(original, "BOUNDS")
    handles = json_variable(original, "HANDLES")
    features = {feature["uid"]: feature for feature in sample["features"]}
    before_visible = {
        row["uid"]: [" ".join(cell.split()) for cell in row["cells"]]
        for row in visible_rows(text)
    }
    expected = copy.deepcopy(before_visible)
    for uid in target_uids:
        feature = features[uid]
        match = re.search(r'<tr data-fk="' + uid + r'"[^>]*>.*?</tr>', text, re.S)
        if not match:
            raise ValueError(f"card row missing: {uid}")
        cells = list(CELL_RE.finditer(match.group(0)))
        cells_new = {5: computed_cell(feature.get("computed_semantic", ""))}
        expected[uid][5] = feature.get("computed_semantic", "")
        if band_vector:
            vector = feature["vector"]
            geometry = f"depth={vector['depth']:.3f} width={vector['width']:.3f} ratio={vector['ratio']:.3f}"
            cells_new[6] = geometry + details_html(feature)
            expected[uid][6] = geometry + " ".join(
                html.unescape(re.sub(r"<[^>]+>", "", details_html(feature))).split()
            )
        cells_new[7] = feature["status"] + " D"
        expected[uid][7] = feature["status"] + " D"
        text = replace_row(text, uid, cells_new)
        if uid in handles:
            handles[uid]["status"] = feature["status"]
    after_visible = {
        row["uid"]: [" ".join(cell.split()) for cell in row["cells"]]
        for row in visible_rows(text)
    }
    changed_expected = {uid: expected[uid] for uid in target_uids}
    changed_actual = {uid: after_visible.get(uid) for uid in target_uids}
    if changed_actual != changed_expected:
        raise ValueError("card visible mismatch: " + json.dumps({
            "expected": changed_expected, "actual": changed_actual,
        }, ensure_ascii=False))
    if json_variable(text, "SPECTRA") != spectra_before or json_variable(text, "BOUNDS") != bounds_before:
        raise ValueError("SPECTRA or BOUNDS changed")
    text = replace_baseline_variable(text, "HANDLES", handles)
    status_map = {feature["uid"]: feature["status"] for feature in sample["features"]}
    text = replace_baseline_variable(text, "FEATURE_STATUSES", status_map)
    text = replace_baseline_variable(text, "ENDPOINT_CAPABILITIES", endpoint_capabilities(sample, handles))
    baseline = review_baseline(
        sample, ledger_rows, text, change_id,
        {"verdict": "corrected", **review}, source_export_revision=export_revision,
    )
    return replace_baseline_variable(text, "REVIEW_BASELINE", baseline)


def run(args):
    root = args.root.resolve()
    card_dir = root / "sample_parse_cards_20261022" / "sample_parse_cards"
    paths = {
        "library": root / "sample_parse_library.json",
        "band": root / "band_kb.json",
        "semantic": root / "semantic_feature_table.json",
        "semantic_csv": root / "semantic_feature_table.csv",
        "ledger": root / "parse_review_ledger.csv",
        "groups": root / "group_rules_v3.json",
        "group_meta": root / "group_rules_v3_meta.json",
        "index": card_dir / "index.html",
        "composite_card": card_dir / COMPOSITE_CARD,
        "band_card": card_dir / BAND_CARD,
        "journal": root / "expert_adjudications.json",
    }
    missing = [name for name, path in paths.items() if not path.exists()]
    if missing:
        raise ValueError(f"missing required surfaces: {missing}")
    library = json.loads(paths["library"].read_text(encoding="utf-8"))
    band = json.loads(paths["band"].read_text(encoding="utf-8"))
    semantic = json.loads(paths["semantic"].read_text(encoding="utf-8"))
    groups = json.loads(paths["groups"].read_text(encoding="utf-8"))
    group_meta = json.loads(paths["group_meta"].read_text(encoding="utf-8"))
    journal = json.loads(paths["journal"].read_text(encoding="utf-8"))
    if library["version_control"]["revision"] != EXPECTED_REVISION:
        raise ValueError("unexpected starting library revision")
    for name, data in (("library", library), ("band", band), ("semantic", semantic)):
        validate_version_history_chain(data, name)
        if data["version_control"]["revision"] != EXPECTED_REVISION:
            raise ValueError(f"unsynchronized starting revision: {name}")
    validate_journal(journal)
    if journal["revision"] != EXPECTED_JOURNAL_REVISION:
        raise ValueError("unexpected starting journal revision")
    sentences_before = copy.deepcopy([sample.get("sentences") for sample in library["samples"]])
    samples_before = {sample["entry"]: copy.deepcopy(sample) for sample in library["samples"]}
    features_before = {
        (sample["entry"], feature["uid"]): copy.deepcopy(feature)
        for sample in library["samples"] for feature in sample.get("features") or []
    }
    target_ids = {(COMPOSITE_ENTRY, "F001"), (COMPOSITE_ENTRY, "F002"), (BAND_ENTRY, "F005")}
    mirrors_before = {}
    for entry, uid in target_ids:
        mirrors_before[(entry, uid)] = {
            "semantic": copy.deepcopy(one(semantic["entries"], entry, uid)),
            "band": copy.deepcopy(one(band["expert_entries"], entry, uid)),
        }
    csv_fields, csv_rows = read_csv(paths["semantic_csv"])
    ledger_fields, ledger_rows = read_csv(paths["ledger"])
    texts = {
        "index": paths["index"].read_text(encoding="utf-8"),
        "composite_card": paths["composite_card"].read_text(encoding="utf-8"),
        "band_card": paths["band_card"].read_text(encoding="utf-8"),
    }
    before_hashes = {name: sha(path) for name, path in paths.items()}
    before_status = dict(collections.Counter(
        feature["status"] for sample in library["samples"] for feature in sample["features"]
    ))
    event_records = []
    cluster_records = []

    def surface_snapshot():
        values = {
            "library": dumps(library), "band": dumps(band), "semantic": dumps(semantic),
            "semantic_csv": write_csv(csv_fields, csv_rows),
            "ledger": write_csv(ledger_fields, ledger_rows),
            "groups": dumps(groups), "group_meta": dumps(group_meta),
            **texts,
        }
        return {name: text_sha(value) for name, value in values.items()}

    def append_event(entry, card_key, review, target_uids, provenance, operation, sample_before, card_before, surface_before):
        next_revision = library["version_control"]["revision"] + 1
        change_id = f"{entry}-r{next_revision}"
        previous_change = library["version_control"]["history"][-1]["change_id"]
        export_revision = max([
            item.get("source_export_revision", 0)
            for item in library["version_control"]["history"] if item.get("source_sample") == entry
        ] or [0]) + 1
        source_change_id = f"geometry-status-consistency-20261228-{change_id}"
        intent = {
            "schema": "geometry-status-consistency-correction/1.0",
            "entry": entry, "target_uids": target_uids, "operation": operation,
            "applied_at": args.applied_at, "review": review,
        }
        export_sha = export_payload_sha256(intent)
        sample = next(sample for sample in library["samples"] if sample["entry"] == entry)
        base_source_change = [
            item["change_id"] for item in library["version_control"]["history"]
            if item.get("source_sample") == entry
        ][-1]
        content_before = {
            name: data["version_control"]["history"][-1]["new_sha256"]
            for name, data in (("library", library), ("band", band), ("semantic", semantic))
        }
        content_after = {
            name: content_sha256(data)
            for name, data in (("library", library), ("band", band), ("semantic", semantic))
        }
        status_changes = {
            uid: {
                "before": {
                    key: features_before[(entry, uid)].get(key)
                    for key in ("status", "reason", "vector", "computed_semantic", "independent_scalar_approved")
                },
                "after": {
                    key: next(feature for feature in sample["features"] if feature["uid"] == uid).get(key)
                    for key in ("status", "reason", "vector", "computed_semantic", "independent_scalar_approved")
                },
            }
            for uid in target_uids
        }
        change_details = {
            "effective_operation": operation,
            "status_changes": status_changes,
            "source_provenance": provenance,
            "cluster_changes": copy.deepcopy(cluster_records),
            "independent_scalar_statistics_unchanged_for_composite_members": True,
            "source_sentences_changed": False,
        }
        for name, data in (("library", library), ("band", band), ("semantic", semantic)):
            vc = data["version_control"]
            if vc["revision"] != next_revision - 1:
                raise ValueError(f"version counter mismatch: {name}")
            vc["revision"] = next_revision
            vc["previous_sha256"] = content_before[name]
            vc["previous_change_id"] = previous_change
            vc["history"].append({
                "change_id": change_id, "revision": next_revision,
                "previous_change_id": previous_change, "applied_at": args.applied_at,
                "operation": operation, "revert_of": None, "verdict": "corrected",
                "review": copy.deepcopy(review), "source_sample": entry,
                "source_export_revision": export_revision, "source_change_id": source_change_id,
                "source_export_sha256": export_sha, "previous_sha256": content_before[name],
                "new_sha256": content_after[name], "sha256_scope": "json_content_excluding_version_control",
                "journal_event_id": change_id,
                "changes": {"status_changes": target_uids},
                "change_details": copy.deepcopy(change_details),
            })
        _, semantic_map, band_map = mirror_maps(
            entry, {feature["uid"]: feature for feature in sample["features"]}, semantic, band,
        )
        feature_snapshots = {}
        mirror_snapshots = {}
        for uid in target_uids:
            feature = next(feature for feature in sample["features"] if feature["uid"] == uid)
            feature_snapshots[uid] = {
                "before": copy.deepcopy(features_before[(entry, uid)]), "after": copy.deepcopy(feature),
            }
            mirror_snapshots[uid] = {
                "before": copy.deepcopy(mirrors_before[(entry, uid)]),
                "after": {"semantic": copy.deepcopy(semantic_map[(entry, uid)]), "band": copy.deepcopy(band_map[(entry, uid)])},
            }
        previous_event = journal["events"][-1]
        surface_after = surface_snapshot()
        event = {
            "format": 1, "event_type": "adjudication", "operation": operation,
            "revert_of": None, "event_id": change_id, "revision": len(journal["events"]) + 1,
            "parent_event_id": previous_event["event_id"],
            "previous_event_sha256": previous_event["event_sha256"], "sample": entry,
            "verdict": "corrected", "review": copy.deepcopy(review), "applied_at": args.applied_at,
            "source_export": {
                "schema_version": 3, "revision": export_revision,
                "change_id": source_change_id, "sha256": export_sha,
            },
            "base": {
                "source_change_id": base_source_change,
                "sample_sha256": sample_sha256(sample_before),
                "card_payload_sha256": card_payload_sha256(card_before),
                "core_content_sha256": content_before,
            },
            "changes": {
                **copy.deepcopy(change_details), "feature_snapshots": feature_snapshots,
                "mirror_snapshots": mirror_snapshots, "cluster_snapshots": copy.deepcopy(cluster_records),
            },
            "surface_sha256_before": surface_before,
            "surface_sha256_after": surface_after,
        }
        event["event_sha256"] = event_sha256(event)
        journal["events"].append(event)
        journal["revision"] = len(journal["events"])
        journal["previous_event_sha256"] = event["event_sha256"]
        event_records.append({
            "entry": entry, "change_id": change_id, "revision": next_revision,
            "event_sha256": event["event_sha256"], "surface_after": surface_after,
        })
        return change_id, export_revision

    # Event 1: resolved parent-shared doublet members, not ordinary independent bands.
    sample = next(sample for sample in library["samples"] if sample["entry"] == COMPOSITE_ENTRY)
    features = {feature["uid"]: feature for feature in sample["features"]}
    parent = features.get("F003")
    if not parent or parent.get("status") != "ok" or parent.get("component_uids") != ["F001", "F002"]:
        raise ValueError("017 parent doublet precondition failed")
    for uid, position, mineral in (("F001", 2.2116, "muscovite"), ("F002", 2.2662, "jarosite")):
        feature = features[uid]
        if feature.get("status") != "geometry_unresolved" or feature.get("parent_uid") != "F003":
            raise ValueError(f"017 {uid} starting state mismatch")
        if feature.get("wavelength") != position or feature.get("attributions") != [mineral]:
            raise ValueError(f"017 {uid} scientific identity mismatch")
        feature["status"] = COMPOSITE_STATUS
        feature["reason"] = COMPOSITE_REASON
        feature["independent_scalar_approved"] = False
        feature["vector"] = {}
        for mirror_name in ("semantic", "band"):
            mirror = next(feature for feature in (semantic["entries"] if mirror_name == "semantic" else band["expert_entries"]) if feature["entry"] == COMPOSITE_ENTRY and feature.get("uid") == uid)
            mirror["status"] = COMPOSITE_STATUS
            mirror["reason"] = COMPOSITE_REASON
            mirror["independent_scalar_approved"] = False
            mirror["vector"] = {}
        for row in (one(csv_rows, COMPOSITE_ENTRY, uid), one(ledger_rows, COMPOSITE_ENTRY, uid)):
            row["status"] = COMPOSITE_STATUS
            row["reason"] = COMPOSITE_REASON
        ledger = one(ledger_rows, COMPOSITE_ENTRY, uid)
        ledger["risks"] = "D"
    review = {
        "reviewer": "", "rationale": "User adjudication: the 017 doublet members and parent-shared geometry are resolved; independent member scalar geometry is not applicable, not unresolved.",
        "confidence": "not_assessed", "evidence_refs": ["feature:F003"], "reviewed_at": args.applied_at,
    }
    # Version identifiers are assigned after the scientific edits but before card baselines are finalized.
    next_revision = library["version_control"]["revision"] + 1
    change_id = f"{COMPOSITE_ENTRY}-r{next_revision}"
    export_revision = max([item.get("source_export_revision", 0) for item in library["version_control"]["history"] if item.get("source_sample") == COMPOSITE_ENTRY] or [0]) + 1
    for uid in ("F001", "F002"):
        ledger = one(ledger_rows, COMPOSITE_ENTRY, uid)
        ledger.update({
            "verdict": "corrected", "note": review["rationale"], "reviewed_at": args.applied_at,
            "review_confidence": "not_assessed", "review_evidence": "feature:F003",
            "source_change_id": change_id, "source_export_revision": str(export_revision),
        })
    refresh_semantic_stats(semantic)
    refresh_group_meta(group_meta, groups, semantic)
    texts["index"] = update_index(texts["index"], COMPOSITE_CARD, ledger_rows, COMPOSITE_ENTRY)
    composite_card_before = texts["composite_card"]
    texts["composite_card"] = update_card(
        texts["composite_card"], sample, ["F001", "F002"], ledger_rows,
        change_id, review, export_revision,
    )
    composite_event = append_event(
        COMPOSITE_ENTRY, "composite_card", review, ["F001", "F002"], {},
        "composite_member_geometry_status_correction", samples_before[COMPOSITE_ENTRY],
        composite_card_before, {name: value for name, value in before_hashes.items() if name != "journal"},
    )

    # Event 2: current AMX4 fingerprint and official spectrum agree; rebuild native band geometry.
    sample = next(sample for sample in library["samples"] if sample["entry"] == BAND_ENTRY)
    feature = next(feature for feature in sample["features"] if feature["uid"] == "F005")
    part = (feature.get("spectral_fingerprint") or {}).get("parts", [])
    if feature.get("status") != "geometry_unresolved" or len(part) != 1:
        raise ValueError("AMX4 F005 starting state mismatch")
    part = part[0]
    if (part.get("left"), part.get("right"), part.get("sensor")) != (2.288, 2.36, "ASDNG"):
        raise ValueError("AMX4 F005 current fingerprint mismatch")
    base = args.usgs.resolve() / "ASCIIdata" / "ASCIIdata_splib07a"
    axis_path = base / "splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt"
    records = [path for path in base.rglob(feature["source"]["record"]) if "errorbars" not in path.parts]
    if len(records) != 1:
        raise ValueError("AMX4 official record is missing or ambiguous")
    record_path = records[0]
    if sha(axis_path) != EXPECTED_AXIS_SHA or sha(record_path) != EXPECTED_RECORD_SHA:
        raise ValueError("AMX4 official source hash mismatch")
    x = numeric_values(axis_path)
    y = numeric_values(record_path)
    valid = np.isfinite(x) & np.isfinite(y) & (np.asarray(y) > -1e30)
    x = list(np.asarray(x)[valid])
    y = list(np.asarray(y)[valid])
    vector = band_geometry(x, y, feature["wavelength"], part["left"], part["right"])
    if abs(vector["full_left"] - 2.288) > 1e-5 or abs(vector["full_right"] - 2.36) > 1e-5:
        raise ValueError("AMX4 recomputed endpoints differ from current fingerprint")
    if vector["cr_at_endpoint"] or vector["raw_at_endpoint"]:
        raise ValueError("AMX4 F005 remains endpoint-limited")
    if abs(vector["cr_band_pos"] - feature["wavelength"]) > 0.02:
        raise ValueError("AMX4 F005 CR center is outside the adjudicated tolerance")
    feature["status"] = "ok"
    feature["reason"] = ""
    feature["vector"] = vector
    feature["computed_semantic"] = (
        f"an absorption centered at {feature['wavelength']:g} microns "
        f"(depth={vector['depth']:.3f}, width={vector['width']:.3f} µm)"
    )
    for mirror in (
        next(item for item in semantic["entries"] if item["entry"] == BAND_ENTRY and item.get("uid") == "F005"),
        next(item for item in band["expert_entries"] if item["entry"] == BAND_ENTRY and item.get("uid") == "F005"),
    ):
        for key in ("status", "reason", "vector", "computed_semantic"):
            mirror[key] = copy.deepcopy(feature[key])
    for row in (one(csv_rows, BAND_ENTRY, "F005"), one(ledger_rows, BAND_ENTRY, "F005")):
        row["status"] = "ok"
        row["reason"] = ""
        if "computed_semantic" in row:
            row["computed_semantic"] = feature["computed_semantic"]
    csv_row = one(csv_rows, BAND_ENTRY, "F005")
    for key in (
        "depth", "width", "ratio", "slope", "abs_slope", "band_pos", "cr_band_pos",
        "center_offset", "center_offset_cr", "left_val", "right_val", "endpoint_mean",
        "left_half_width", "right_half_width", "half_width_ratio",
    ):
        if key in csv_row and vector.get(key) is not None:
            csv_row[key] = str(vector[key])
    ledger = one(ledger_rows, BAND_ENTRY, "F005")
    ledger["risks"] = "D"
    cluster = next(
        cluster for cluster in groups["明矾石 alunite"]["features"]
        if cluster.get("center") == 2.32
    )
    cluster_before = copy.deepcopy(cluster)
    if BAND_ENTRY not in cluster["entries"]:
        cluster["entries"].append(BAND_ENTRY)
    recompute_cluster("明矾石 alunite", cluster, semantic["entries"])
    cluster_records.clear()
    cluster_records.append({
        "group": "明矾石 alunite", "center": 2.32, "uid": "F005",
        "before": cluster_before, "after": copy.deepcopy(cluster),
    })
    review = {
        "reviewer": "", "rationale": "Official ASDNG recomputation confirms the current 2.288–2.360 µm fingerprint brackets the 2.32 µm alunite band; the older 2.170–2.236 µm reason is stale and is cleared.",
        "confidence": "not_assessed", "evidence_refs": ["feature:F005", "record:" + feature["source"]["record"]],
        "reviewed_at": args.applied_at,
    }
    next_revision = library["version_control"]["revision"] + 1
    change_id = f"{BAND_ENTRY}-r{next_revision}"
    export_revision = max([item.get("source_export_revision", 0) for item in library["version_control"]["history"] if item.get("source_sample") == BAND_ENTRY] or [0]) + 1
    ledger.update({
        "verdict": "corrected", "note": review["rationale"], "reviewed_at": args.applied_at,
        "review_confidence": "not_assessed", "review_evidence": ";".join(review["evidence_refs"]),
        "source_change_id": change_id, "source_export_revision": str(export_revision),
    })
    refresh_semantic_stats(semantic)
    refresh_group_meta(group_meta, groups, semantic)
    texts["index"] = update_index(texts["index"], BAND_CARD, ledger_rows, BAND_ENTRY)
    band_card_before = texts["band_card"]
    texts["band_card"] = update_card(
        texts["band_card"], sample, ["F005"], ledger_rows,
        change_id, review, export_revision, band_vector=True,
    )
    provenance = {
        "F005": {
            "axis": axis_path.name, "axis_sha256": EXPECTED_AXIS_SHA,
            "record": str(record_path.relative_to(base)).replace("\\", "/"),
            "record_sha256": EXPECTED_RECORD_SHA,
            "geometry_algorithm": "B033_geometry.band_geometry",
            "continuum_method": vector["continuum_method"], "center_tolerance": 0.02,
        }
    }
    band_event = append_event(
        BAND_ENTRY, "band_card", review, ["F005"], provenance,
        "native_band_geometry_status_correction", samples_before[BAND_ENTRY],
        band_card_before, event_records[-1]["surface_after"],
    )

    if sentences_before != [sample.get("sentences") for sample in library["samples"]]:
        raise ValueError("source sentences changed")
    target_ids = {(COMPOSITE_ENTRY, "F001"), (COMPOSITE_ENTRY, "F002"), (BAND_ENTRY, "F005")}
    for sample in library["samples"]:
        for feature in sample["features"]:
            key = (sample["entry"], feature["uid"])
            if key not in target_ids and feature != features_before[key]:
                raise ValueError(f"non-target feature changed: {key}")
    for name, data in (("library", library), ("band", band), ("semantic", semantic)):
        validate_version_history_chain(data, name)
    validate_journal(journal)
    after_status = dict(collections.Counter(
        feature["status"] for sample in library["samples"] for feature in sample["features"]
    ))
    writes = {
        paths["library"]: dumps(library), paths["band"]: dumps(band),
        paths["semantic"]: dumps(semantic),
        paths["semantic_csv"]: write_csv(csv_fields, csv_rows),
        paths["ledger"]: write_csv(ledger_fields, ledger_rows),
        paths["groups"]: dumps(groups), paths["group_meta"]: dumps(group_meta),
        paths["index"]: texts["index"], paths["composite_card"]: texts["composite_card"],
        paths["band_card"]: texts["band_card"], paths["journal"]: dumps(journal),
    }
    after_hashes = {name: text_sha(content) for name, content in (
        ("library", writes[paths["library"]]), ("band", writes[paths["band"]]),
        ("semantic", writes[paths["semantic"]]), ("semantic_csv", writes[paths["semantic_csv"]]),
        ("ledger", writes[paths["ledger"]]), ("groups", writes[paths["groups"]]),
        ("group_meta", writes[paths["group_meta"]]), ("index", writes[paths["index"]]),
        ("composite_card", writes[paths["composite_card"]]), ("band_card", writes[paths["band_card"]]),
        ("journal", writes[paths["journal"]]),
    )}
    plan_input = {
        "schema": "geometry-status-consistency-repair-plan/1.0", "applied_at": args.applied_at,
        "events": [composite_event, band_event], "sha256_before": before_hashes,
        "sha256_after": after_hashes,
    }
    plan_id = hashlib.sha256(json.dumps(plan_input, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
    if args.expect_plan and args.expect_plan != plan_id:
        raise ValueError(f"plan ID mismatch: expected {args.expect_plan}, computed {plan_id}")
    report = {
        "schema": "geometry-status-consistency-repair/1.0",
        "mode": "applied" if args.apply else "dry-run", "plan_id": plan_id,
        "applied_at": args.applied_at, "events": [composite_event, band_event],
        "targets": sorted(target_ids), "status_before": before_status, "status_after": after_status,
        "F005_vector": vector, "cluster_changes": cluster_records,
        "source_sentences_changed": False, "non_target_features_changed": 0,
        "sha256_before": before_hashes, "sha256_after": after_hashes,
        "main_library_modified": bool(args.apply),
        "external_validation_claimed": False,
    }
    if args.apply:
        atomic_write_many(writes)
        actual = {name: sha(path) for name, path in paths.items()}
        if actual != after_hashes:
            raise ValueError("post-write surface hash mismatch")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "mode": report["mode"], "plan_id": plan_id, "events": [composite_event, band_event],
        "status_before": before_status, "status_after": after_status,
        "F005": {key: vector[key] for key in ("raw_band_pos", "cr_band_pos", "depth", "width", "cr_at_endpoint", "raw_at_endpoint")},
    }, ensure_ascii=False, indent=2))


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
