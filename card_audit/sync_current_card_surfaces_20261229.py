#!/usr/bin/env python3
"""Synchronize derived surfaces to current structured cards without changing science."""
import argparse
import collections
import copy
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from adjudication_common import (
    card_payload_sha256, event_sha256, export_payload_sha256, json_variable,
    review_baseline, sample_sha256, validate_journal,
)
from apply_B003_reaudit import replace_row
from apply_B030_reaudit import sha
from atomic_writes import atomic_write_many, writer_lock
from import_verdict import content_sha256, replace_baseline_variable, validate_version_history_chain, write_csv
from normalize_feature_semantic_tables import visible_rows

START_REVISION = 1137
START_JOURNAL_EVENTS = 1136

TASKS = {
    "alunite.5+MuscCU91-250A AMX4": {
        "card": "003_alunite.5+MuscCU91-250A_AMX4.html",
        "csv": {"F003": ["status"]}, "ledger": {"F003": ["status"]},
    },
    "Chlorite Phyllite CU91-238A": {
        "card": "005_Chlorite_Phyllite_CU91-238A.html",
        "csv": {"F001": ["status"], "F002": ["status"]},
        "ledger": {"F001": ["status"], "F002": ["status"]},
    },
    "Kalun+kaol+gth mv2-ar3": {
        "card": "062_Kalun+kaol+gth_mv2-ar3.html", "band": {"F004": ["spectral_fingerprint"]},
    },
    "Halloysite + others CU91-242D": {
        "card": "066_Halloysite_+_others_CU91-242D.html", "band": {"F003": ["spectral_fingerprint"]},
    },
    "Alunite+Dickite  MV99-6-26b": {
        "card": "067_Alunite+Dickite__MV99-6-26b.html", "band": {"F005": ["spectral_fingerprint"]},
    },
    "Pyrophyl.50+Ca-Mont.50 AMX16": {
        "card": "071_Pyrophyl.50+Ca-Mont.50_AMX16.html", "band": {"F003": ["spectral_fingerprint"]},
    },
    "Albite HS324 Plagioclase": {
        "card": "199_Albite_HS324_Plagioclase.html", "ledger": {"F001": ["reason"]},
    },
    "Microcline HS103 Feldspar": {
        "card": "308_Microcline_HS103_Feldspar.html",
        "band": {"F001": ["sentence_ids"], "F003": ["sentence_ids"], "F004": ["sentence_ids"], "F005": ["sentence_ids"]},
    },
    "Hematite_Coatd_Qtz BR93-25B": {
        "card": "165_Hematite_Coatd_Qtz_BR93-25B.html", "presentation": "components_F005",
    },
    "Nanohematite BR93-34B2": {
        "card": "171_Nanohematite_BR93-34B2.html", "presentation": "visible_ok_F002",
    },
}


def dumps(value):
    return json.dumps(value, ensure_ascii=False, indent=1) + "\n"


def text_sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_csv(path):
    import csv
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        return reader.fieldnames, list(reader)


def one(rows, entry, uid):
    matches = [row for row in rows if row.get("entry") == entry and row.get("uid") == uid]
    if len(matches) != 1:
        raise ValueError(f"identity missing or ambiguous: {entry} {uid}")
    return matches[0]


def run(args):
    root = args.root.resolve()
    cards_dir = root / "sample_parse_cards_20261022" / "sample_parse_cards"
    paths = {
        "library": root / "sample_parse_library.json", "band": root / "band_kb.json",
        "semantic": root / "semantic_feature_table.json", "semantic_csv": root / "semantic_feature_table.csv",
        "ledger": root / "parse_review_ledger.csv", "groups": root / "group_rules_v3.json",
        "group_meta": root / "group_rules_v3_meta.json", "calibration": root / "modifier_calibration.json",
        "index": cards_dir / "index.html", "journal": root / "expert_adjudications.json",
    }
    for entry, task in TASKS.items():
        paths["card:" + entry] = cards_dir / task["card"]
    missing = [str(path) for path in paths.values() if not path.exists()]
    if missing:
        raise ValueError(f"missing surfaces: {missing}")
    library = json.loads(paths["library"].read_text(encoding="utf-8"))
    band = json.loads(paths["band"].read_text(encoding="utf-8"))
    semantic = json.loads(paths["semantic"].read_text(encoding="utf-8"))
    journal = json.loads(paths["journal"].read_text(encoding="utf-8"))
    groups_text = paths["groups"].read_text(encoding="utf-8")
    group_meta_text = paths["group_meta"].read_text(encoding="utf-8")
    calibration_text = paths["calibration"].read_text(encoding="utf-8")
    index_text = paths["index"].read_text(encoding="utf-8")
    if library["version_control"]["revision"] != START_REVISION or journal["revision"] != START_JOURNAL_EVENTS:
        raise ValueError("unexpected starting revision")
    for name, data in (("library", library), ("band", band), ("semantic", semantic)):
        validate_version_history_chain(data, name)
        if data["version_control"]["revision"] != START_REVISION:
            raise ValueError(f"unsynchronized core revision: {name}")
    validate_journal(journal)
    samples = {sample["entry"]: sample for sample in library["samples"]}
    if set(TASKS) - set(samples):
        raise ValueError("target entry missing from library")
    features_before = {
        (sample["entry"], feature["uid"]): copy.deepcopy(feature)
        for sample in library["samples"] for feature in sample["features"]
    }
    sentences_before = copy.deepcopy([sample["sentences"] for sample in library["samples"]])
    csv_fields, csv_rows = read_csv(paths["semantic_csv"])
    ledger_fields, ledger_rows = read_csv(paths["ledger"])
    card_texts = {entry: paths["card:" + entry].read_text(encoding="utf-8") for entry in TASKS}
    before_hashes = {name: sha(path) for name, path in paths.items()}
    event_summaries = []

    def surfaces(entry):
        values = {
            "library": dumps(library), "band": dumps(band), "semantic": dumps(semantic),
            "semantic_csv": write_csv(csv_fields, csv_rows), "ledger": write_csv(ledger_fields, ledger_rows),
            "groups": groups_text, "group_meta": group_meta_text, "calibration": calibration_text,
            "index_readonly": index_text, "card": card_texts[entry],
        }
        return {name: text_sha(value) for name, value in values.items()}

    for entry, task in TASKS.items():
        sample = samples[entry]
        features = {feature["uid"]: feature for feature in sample["features"]}
        surface_before = surfaces(entry)
        sample_before = copy.deepcopy(sample)
        card_before = card_texts[entry]
        mirror_edits = []
        table_edits = []
        presentation_edits = []
        for uid, fields in task.get("band", {}).items():
            mirror = one(band["expert_entries"], entry, uid)
            for field in fields:
                before = copy.deepcopy(mirror.get(field))
                after = copy.deepcopy(features[uid].get(field))
                if before == after:
                    raise ValueError(f"band synchronization is already a no-op: {entry} {uid} {field}")
                mirror[field] = after
                mirror_edits.append({"uid": uid, "surface": "band", "field": field, "before": before, "after": after})
        for table_name, rows in (("semantic_csv", csv_rows), ("ledger", ledger_rows)):
            for uid, fields in task.get("csv" if table_name == "semantic_csv" else "ledger", {}).items():
                row = one(rows, entry, uid)
                feature = features[uid]
                for field in fields:
                    after = feature.get(field) or ""
                    before = row.get(field, "")
                    if before == after:
                        raise ValueError(f"table synchronization is already a no-op: {entry} {uid} {field}")
                    row[field] = after
                    table_edits.append({"uid": uid, "surface": table_name, "field": field, "before": before, "after": after})
        if task.get("presentation") == "components_F005":
            uid = "F005"
            feature = features[uid]
            if feature.get("component_uids") != ["F003", "F004"]:
                raise ValueError("165 F005 component baseline mismatch")
            components = (
                json_variable(card_texts[entry], "FEATURE_COMPONENTS")
                if "var FEATURE_COMPONENTS = " in card_texts[entry] else {}
            )
            if uid in components:
                raise ValueError("165 F005 component map unexpectedly exists")
            components[uid] = {
                "component_uids": copy.deepcopy(feature["component_uids"]),
                "component_roles": copy.deepcopy(feature["component_roles"]),
                "relation": feature.get("relation"),
                "centers": {component: features[component]["wavelength"] for component in feature["component_uids"]},
            }
            card_texts[entry] = replace_baseline_variable(card_texts[entry], "FEATURE_COMPONENTS", components)
            presentation_edits.append({"uid": uid, "field": "FEATURE_COMPONENTS", "after": components[uid]})
        elif task.get("presentation") == "visible_ok_F002":
            uid = "F002"
            if features[uid].get("status") != "ok":
                raise ValueError("171 F002 scientific status is not ok")
            row = next(row for row in visible_rows(card_texts[entry]) if row["uid"] == uid)
            if row["cells"][7] != "B":
                raise ValueError("171 F002 visible baseline mismatch")
            card_texts[entry] = replace_row(card_texts[entry], uid, {7: "ok B"})
            presentation_edits.append({"uid": uid, "field": "visible_status", "before": "B", "after": "ok B"})

        next_revision = library["version_control"]["revision"] + 1
        change_id = f"{entry}-r{next_revision}"
        previous_change = library["version_control"]["history"][-1]["change_id"]
        base_source_ids = [
            item["change_id"] for item in library["version_control"]["history"]
            if item.get("source_sample") == entry
        ]
        base_source_change = base_source_ids[-1] if base_source_ids else None
        export_revision = max([
            item.get("source_export_revision", 0) for item in library["version_control"]["history"]
            if item.get("source_sample") == entry
        ] or [0]) + 1
        source_change_id = f"card-structured-surface-sync-20261229-{next_revision}"
        review = {
            "reviewer": "", "rationale": "Synchronized derived mirrors and presentation fields to the current structured card record; scientific feature content and source sentences are unchanged.",
            "confidence": "not_assessed", "evidence_refs": ["sample:" + entry], "reviewed_at": args.applied_at,
        }
        intent = {
            "schema": "card-structured-surface-synchronization/1.0", "entry": entry,
            "mirror_edits": mirror_edits, "table_edits": table_edits,
            "presentation_edits": presentation_edits, "applied_at": args.applied_at,
        }
        export_sha = export_payload_sha256(intent)
        baseline = review_baseline(
            sample, ledger_rows, card_texts[entry], change_id,
            {"verdict": "corrected", **review}, source_export_revision=export_revision,
        )
        card_texts[entry] = replace_baseline_variable(card_texts[entry], "REVIEW_BASELINE", baseline)
        content_before = {
            name: data["version_control"]["history"][-1]["new_sha256"]
            for name, data in (("library", library), ("band", band), ("semantic", semantic))
        }
        content_after = {name: content_sha256(data) for name, data in (("library", library), ("band", band), ("semantic", semantic))}
        if content_after["library"] != content_before["library"] or content_after["semantic"] != content_before["semantic"]:
            raise ValueError("scientific library/semantic content changed during derived synchronization")
        change_details = {
            "effective_operation": "current_card_structured_surface_synchronization",
            "scientific_content_changed": False, "mirror_edits": mirror_edits,
            "table_edits": table_edits, "presentation_edits": presentation_edits,
            "source_sentences_changed": False,
        }
        for name, data in (("library", library), ("band", band), ("semantic", semantic)):
            vc = data["version_control"]
            vc["revision"] = next_revision
            vc["previous_sha256"] = content_before[name]
            vc["previous_change_id"] = previous_change
            vc["history"].append({
                "change_id": change_id, "revision": next_revision, "previous_change_id": previous_change,
                "applied_at": args.applied_at, "operation": "presentation_correction", "revert_of": None,
                "verdict": "corrected", "review": copy.deepcopy(review), "source_sample": entry,
                "source_export_revision": export_revision, "source_change_id": source_change_id,
                "source_export_sha256": export_sha, "previous_sha256": content_before[name],
                "new_sha256": content_after[name], "sha256_scope": "json_content_excluding_version_control",
                "journal_event_id": change_id, "changes": {"derived_surfaces_synchronized": True},
                "change_details": copy.deepcopy(change_details),
            })
        surface_after = surfaces(entry)
        previous_event = journal["events"][-1]
        event = {
            "format": 1, "event_type": "adjudication", "operation": "presentation_correction",
            "revert_of": None, "event_id": change_id, "revision": len(journal["events"]) + 1,
            "parent_event_id": previous_event["event_id"], "previous_event_sha256": previous_event["event_sha256"],
            "sample": entry, "verdict": "corrected", "review": copy.deepcopy(review), "applied_at": args.applied_at,
            "source_export": {"schema_version": 3, "revision": export_revision, "change_id": source_change_id, "sha256": export_sha},
            "base": {
                "source_change_id": base_source_change, "sample_sha256": sample_sha256(sample_before),
                "card_payload_sha256": card_payload_sha256(card_before), "core_content_sha256": content_before,
            },
            "changes": change_details,
            "surface_sha256_before": surface_before, "surface_sha256_after": surface_after,
        }
        event["event_sha256"] = event_sha256(event)
        journal["events"].append(event)
        journal["revision"] = len(journal["events"])
        journal["previous_event_sha256"] = event["event_sha256"]
        event_summaries.append({
            "entry": entry, "change_id": change_id, "revision": next_revision,
            "mirror_edits": len(mirror_edits), "table_edits": len(table_edits),
            "presentation_edits": len(presentation_edits), "event_sha256": event["event_sha256"],
        })

    for sample in library["samples"]:
        for feature in sample["features"]:
            if feature != features_before[(sample["entry"], feature["uid"])]:
                raise ValueError("scientific feature changed during surface synchronization")
    if sentences_before != [sample["sentences"] for sample in library["samples"]]:
        raise ValueError("source sentences changed")
    for name, data in (("library", library), ("band", band), ("semantic", semantic)):
        validate_version_history_chain(data, name)
    validate_journal(journal)
    writes = {
        paths["library"]: dumps(library), paths["band"]: dumps(band), paths["semantic"]: dumps(semantic),
        paths["semantic_csv"]: write_csv(csv_fields, csv_rows), paths["ledger"]: write_csv(ledger_fields, ledger_rows),
        paths["journal"]: dumps(journal),
    }
    for entry in TASKS:
        writes[paths["card:" + entry]] = card_texts[entry]
    after_hashes = {name: sha(path) for name, path in paths.items()}
    for path, content in writes.items():
        name = next(name for name, candidate in paths.items() if candidate == path)
        after_hashes[name] = text_sha(content)
    plan_input = {
        "schema": "card-structured-surface-sync-plan/1.0", "applied_at": args.applied_at,
        "events": event_summaries, "sha256_before": before_hashes, "sha256_after": after_hashes,
    }
    plan_id = hashlib.sha256(json.dumps(plan_input, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    if args.expect_plan and args.expect_plan != plan_id:
        raise ValueError(f"plan mismatch: expected {args.expect_plan}, computed {plan_id}")
    report = {
        "schema": "card-structured-surface-synchronization/1.0",
        "mode": "applied" if args.apply else "dry-run", "plan_id": plan_id,
        "applied_at": args.applied_at, "events": event_summaries,
        "cards_touched": len(TASKS), "mirror_edits": sum(item["mirror_edits"] for item in event_summaries),
        "table_edits": sum(item["table_edits"] for item in event_summaries),
        "presentation_edits": sum(item["presentation_edits"] for item in event_summaries),
        "scientific_feature_content_changed": False, "source_sentences_changed": False,
        "library_revision_after": library["version_control"]["revision"],
        "journal_events_after": journal["revision"],
        "sha256_before": before_hashes, "sha256_after": after_hashes,
        "external_validation_claimed": False,
    }
    if args.apply:
        atomic_write_many(writes)
        actual = {name: sha(path) for name, path in paths.items()}
        if actual != after_hashes:
            raise ValueError("post-write hash mismatch")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in (
        "mode", "plan_id", "cards_touched", "mirror_edits", "table_edits",
        "presentation_edits", "library_revision_after", "journal_events_after",
    )}, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--applied-at", required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--expect-plan")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with writer_lock(args.root.resolve()):
        run(args)


if __name__ == "__main__":
    main()
