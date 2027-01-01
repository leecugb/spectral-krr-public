#!/usr/bin/env python3
"""Create a new schema-3 forward inverse verdict for a sample's latest event."""
import argparse
import copy
import csv
import datetime
import json
import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from adjudication_common import card_payload_sha256, ensure_edge_handles, ensure_feature_region_handles, ensure_other_interval_handles, ensure_peak_handles, json_variable, sample_sha256, validate_journal
from build_feature_fingerprints import build_feature_fingerprint, make_part
from normalize_feature_semantic_tables import split_attribution


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--sample", required=True)
    parser.add_argument("--reviewer", default="")
    parser.add_argument("--rationale", default="")
    parser.add_argument("--reviewed-at")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    library = json.loads((root / "sample_parse_library.json").read_text(encoding="utf-8"))
    sample = next(sample for sample in library["samples"] if sample["entry"] == args.sample)
    journal = json.loads((root / "expert_adjudications.json").read_text(encoding="utf-8"))
    validate_journal(journal)
    events = [event for event in journal["events"] if event.get("sample") == args.sample and event.get("event_type") == "adjudication"]
    if not events:
        raise ValueError("sample has no adjudication event to revert")
    target = events[-1]
    if target.get("operation", "adjudication") == "revert":
        raise ValueError("latest event is already a revert; review the new state instead of chaining automatic inverses")
    if target["source_export"].get("schema_version") != 3:
        raise ValueError("automatic forward revert currently requires a schema-3 source event")
    history = [item for item in library["version_control"]["history"] if item.get("source_sample") == args.sample]
    if not history or history[-1]["change_id"] != target["event_id"]:
        raise ValueError("target is not the sample's latest core event")
    from apply_B030_reaudit import sha
    status = json.loads((Path(__file__).resolve().parent / "semantic_reaudit_v2/status.json").read_text(encoding="utf-8"))
    filename = next(card["card"] for card in status["cards"] if card["entry"] == args.sample)
    card_path = root / "sample_parse_cards_20261022/sample_parse_cards" / filename
    text = card_path.read_text(encoding="utf-8")
    handles = json_variable(text, "HANDLES")
    spectra = json_variable(text, "SPECTRA")
    # Mirror the importer's read-only derived-handle view so the inverse
    # current_endpoints contract covers exactly the same HANDLES identities.
    ensure_feature_region_handles(sample, handles, spectra)
    ensure_peak_handles(sample, handles, spectra)
    ensure_edge_handles(sample, handles, spectra)
    ensure_other_interval_handles(sample, handles, spectra)
    current = {uid: {"L": handle["L"], "R": handle["R"], "curve": handle["curve"], "sensor": spectra[handle["curve"]].get("sensor", ""), "record": spectra[handle["curve"]].get("record", ""), "measurement": spectra[handle["curve"]].get("measurement", ""), "meta_html": spectra[handle["curve"]].get("meta_html", ""), "status": handle.get("status", ""), "draggable": handle.get("draggable") is True, "provisional": handle.get("status") == "geometry_unresolved"} for uid, handle in handles.items()}
    modified = {}
    changes = target.get("changes") or {}
    for uid, change in (changes.get("endpoints") or {}).items():
        if uid not in handles:
            raise ValueError(f"event references missing handle: {uid}")
        after_curve = change["after"].get("curve", handles[uid]["curve"])
        if handles[uid]["L"] != change["after"]["L"] or handles[uid]["R"] != change["after"]["R"] or handles[uid]["curve"] != after_curve:
            raise ValueError(f"current endpoint/reference differs from the event after-state on {uid}")
        before_curve = change["before"].get("curve", handles[uid]["curve"])
        if before_curve not in range(len(spectra)):
            raise ValueError(f"invalid historical reference curve on {uid}")
        curve = spectra[before_curve]
        before_baseline = {"L": handles[uid]["L"], "R": handles[uid]["R"], "curve": handles[uid]["curve"], "sensor": current[uid].get("sensor", ""), "record": current[uid].get("record", ""), "measurement": current[uid].get("measurement", "")}
        modified[uid] = {**current[uid], "L": change["before"]["L"], "R": change["before"]["R"], "curve": before_curve, "sensor": change["before"].get("sensor", curve.get("sensor", "")), "record": change["before"].get("record", curve.get("record", "")), "measurement": change["before"].get("measurement", curve.get("measurement", "")), "meta_html": curve.get("meta_html", ""), "before": before_baseline}
        handles[uid]["L"] = change["before"]["L"]; handles[uid]["R"] = change["before"]["R"]; handles[uid]["curve"] = before_curve
        current[uid].update({"L": change["before"]["L"], "R": change["before"]["R"], "curve": before_curve, "sensor": curve.get("sensor", ""), "record": curve.get("record", ""), "measurement": curve.get("measurement", ""), "meta_html": curve.get("meta_html", "")})
    features = {feature["uid"]: feature for feature in sample["features"]}
    edits = {}
    for uid, fields in (changes.get("feature_edits") or {}).items():
        for field, change in fields.items():
            if field != "semantic":
                raise ValueError("only expert narrative inverse edits are supported")
            current_narrative = split_attribution(features[uid]["semantic"])[0].strip()
            event_after = split_attribution(change["after"])[0].strip()
            if current_narrative != event_after:
                raise ValueError(f"current semantic differs from the event after-state on {uid}")
            edits.setdefault(uid, {})[field] = {"before": current_narrative, "after": change["before"]}
    with (root / "parse_review_ledger.csv").open(encoding="utf-8-sig", newline="") as stream:
        ledger = list(csv.DictReader(stream))
    ledger_map = {(row["entry"], row["uid"]): row for row in ledger}
    current_adjudications = {uid: {"verdict": ledger_map[(args.sample, uid)].get("verdict") or "pending", "rationale": ledger_map[(args.sample, uid)].get("note") or ""} for uid in features}
    adjudications = {}
    for uid, change in (changes.get("adjudications") or {}).items():
        current_value = current_adjudications[uid]
        expected_after = {"verdict": change["after"]["verdict"], "rationale": change["after"].get("rationale") or ""}
        if current_value != expected_after:
            raise ValueError(f"current adjudication differs from the event after-state on {uid}")
        adjudications[uid] = {"before": copy.deepcopy(current_value), "after": copy.deepcopy(change["before"])}
        current_adjudications[uid] = copy.deepcopy(change["before"])
    card_data = {"handles": handles, "spectra": spectra, "sha256": sha(card_path)}
    fingerprints = {}
    for uid in modified:
        part, error = make_part(features[uid], card_data)
        if error:
            raise ValueError(f"cannot create inverse fingerprint on {uid}: {error}")
        fingerprints[uid] = {"status": "recorded", "reason": None, "parts": [part]}
    for feature in sample["features"]:
        if feature["feature_type"] != "ratio":
            continue
        old_parts = (feature.get("spectral_fingerprint") or {}).get("parts", [])
        if not any(part.get("source_uid") in modified for part in old_parts):
            continue
        fingerprint = build_feature_fingerprint(feature, sample["features"], card_data)
        if fingerprint["status"] != "recorded":
            raise ValueError(f"cannot create inverse ratio fingerprint on {feature['uid']}")
        fingerprints[feature["uid"]] = fingerprint
    snapshots = (target.get("changes") or {}).get("feature_snapshots") or {}
    restore_features = {uid: copy.deepcopy(snapshot["before"]) for uid, snapshot in snapshots.items()}
    restore_mirrors = {uid: copy.deepcopy(snapshot["before"]) for uid, snapshot in (target.get("changes") or {}).get("mirror_snapshots", {}).items()}
    restore_clusters = [{"group": item["group"], "center": item["center"], "uid": item["uid"], "before": copy.deepcopy(item["before"])} for item in (target.get("changes") or {}).get("cluster_snapshots", [])]
    status_snapshot_inverse = (
        set(restore_features)
        and set(restore_features) == set(changes.get("status_changes") or {})
        and not modified and not edits and not fingerprints
    )
    if status_snapshot_inverse:
        for uid, snapshot in snapshots.items():
            if features.get(uid) != snapshot.get("after"):
                raise ValueError(f"current status feature differs from the event after-state on {uid}")
    elif set(restore_features) != set(modified) | set(edits) | set(fingerprints) - set(modified):
        raise ValueError("journal snapshots do not cover exactly the inverse feature set")
    source_revision = max(item.get("source_export_revision", 0) for item in history) + 1
    previous_source_id = history[-1]["source_change_id"]
    source_change_id = "revert-" + uuid.uuid4().hex
    verdict_value = "corrected" if modified or edits else "pending"
    reviewed_at = args.reviewed_at or datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
    review = {"reviewer": args.reviewer.strip(), "rationale": args.rationale.strip(), "confidence": "not_assessed", "evidence_refs": ["sample:" + args.sample], "reviewed_at": reviewed_at}
    last = {"change_id": source_change_id, "revision": source_revision, "previous_revision": source_revision - 1, "previous_change_id": previous_source_id, "ts": reviewed_at, "verdict": verdict_value, "note": review["rationale"], "reviewer": review["reviewer"], "changes": {"endpoints": sorted(modified), "feature_edits": sorted(edits), "fingerprints": sorted(fingerprints), "feature_adjudications": sorted(adjudications)}}
    verdict = {
        "schema_version": 3, "scope": "sample", "sample": args.sample, "verdict": verdict_value,
        "operation": "revert", "revert_of": target["event_id"], "note": review["rationale"], "review": review,
        "baseline": {"source_change_id": target["event_id"], "sample_sha256": sample_sha256(sample), "card_payload_sha256": card_payload_sha256(text)},
        "current_endpoints": current, "modified_endpoints": modified, "manual_endpoints": copy.deepcopy(modified),
        "feature_edits": edits, "feature_adjudications": adjudications, "current_adjudications": current_adjudications,
        "feature_fingerprints": fingerprints, "restore_features": restore_features, "restore_mirrors": restore_mirrors, "restore_clusters": restore_clusters, "version_control": {"format": 1, "revision": source_revision, "previous_revision": source_revision - 1, "previous_change_id": previous_source_id, "history": [last]},
        "storage_available": True, "storage_scope": "offline_deterministic_reverter", "submission_ready": True, "ts": reviewed_at,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(verdict, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"sample": args.sample, "revert_of": target["event_id"], "verdict": verdict_value, "endpoints": sorted(modified), "feature_edits": sorted(edits), "adjudications": sorted(adjudications), "output": str(args.output)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
