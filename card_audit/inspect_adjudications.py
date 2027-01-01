#!/usr/bin/env python3
"""Read-only validation, navigation, and diff display for adjudication history."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from adjudication_common import sample_sha256, validate_journal
from apply_B030_reaudit import identity
from import_verdict import content_sha256

FILES = {
    "library": "sample_parse_library.json",
    "band": "band_kb.json",
    "semantic": "semantic_feature_table.json",
    "semantic_csv": "semantic_feature_table.csv",
    "ledger": "parse_review_ledger.csv",
    "groups": "group_rules_v3.json",
    "group_meta": "group_rules_v3_meta.json",
    "calibration": "modifier_calibration.json",
}
COMPOSITE_CARD = "017_Muscov+Jaros_CU93-314_coating.html"
BAND_CARD = "003_alunite.5+MuscCU91-250A_AMX4.html"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_core(data, name):
    vc = data.get("version_control") or {}
    history = vc.get("history")
    if vc.get("format") != 1 or not isinstance(history, list) or vc.get("revision") != len(history):
        raise ValueError(f"invalid {name} version-control head")
    previous_id = None
    previous_hash = None
    change_ids = set()
    for index, event in enumerate(history, 1):
        if event.get("revision") != index or event.get("previous_change_id") != previous_id:
            raise ValueError(f"broken {name} revision chain at {index}")
        if event.get("change_id") in change_ids:
            raise ValueError(f"duplicate {name} change ID: {event.get('change_id')}")
        change_ids.add(event.get("change_id"))
        if index > 1 and event.get("previous_sha256") != previous_hash:
            raise ValueError(f"broken {name} content parent at {index}")
        if not isinstance(event.get("new_sha256"), str):
            raise ValueError(f"missing {name} content hash at {index}")
        previous_id = event.get("change_id")
        previous_hash = event.get("new_sha256")
    if history and content_sha256(data) != history[-1]["new_sha256"]:
        raise ValueError(f"current {name} content does not match its history head")
    if vc.get("previous_change_id") != (history[-2]["change_id"] if len(history) > 1 else None):
        raise ValueError(f"invalid {name} previous-change head")
    return history


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--sample")
    parser.add_argument("--change-id")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    data = {name: json.loads((root / filename).read_text(encoding="utf-8")) for name, filename in FILES.items() if name in {"library", "band", "semantic"}}
    histories = {name: validate_core(value, name) for name, value in data.items()}
    if len({len(history) for history in histories.values()}) != 1:
        raise ValueError("core history lengths differ")
    library_features = [feature for sample in data["library"]["samples"] for feature in sample["features"]]
    keys = [(feature["entry"], feature.get("uid")) for feature in library_features]
    if any(not uid for _, uid in keys) or len(set(keys)) != len(keys):
        raise ValueError("library UID identity is incomplete or ambiguous")
    for name, collection in (("band", data["band"]["expert_entries"]), ("semantic", data["semantic"]["entries"])):
        mirror = {(feature["entry"], feature.get("uid")): feature for feature in collection}
        if len(mirror) != len(collection):
            raise ValueError(f"duplicate {name} UID identity")
        for feature in library_features:
            other = mirror.get((feature["entry"], feature["uid"]))
            if other is None or identity(other) != identity(feature):
                raise ValueError(f"UID/legacy mirror mismatch on {feature['entry']} {feature['uid']}")
    journal_path = root / "expert_adjudications.json"
    journal = json.loads(journal_path.read_text(encoding="utf-8")) if journal_path.exists() else {"format": 1, "revision": 0, "previous_event_sha256": None, "events": []}
    validate_journal(journal)
    events = [event for event in journal["events"] if not args.sample or event.get("sample") == args.sample]
    if args.change_id:
        events = [event for event in events if event.get("event_id") == args.change_id]
        if len(events) != 1:
            raise ValueError(f"change ID not found: {args.change_id}")
    if journal["events"] and not args.sample and not args.change_id:
        latest = journal["events"][-1]
        for name, expected in latest["surface_sha256_after"].items():
            if name in {"index", "index_readonly"}:
                path = root / "sample_parse_cards_20261022/sample_parse_cards/index.html"
            elif name in {"composite_card", "band_card"}:
                filename = COMPOSITE_CARD if name == "composite_card" else BAND_CARD
                path = root / "sample_parse_cards_20261022/sample_parse_cards" / filename
            elif name == "card":
                entry = latest["sample"]
                status = json.loads((Path(__file__).resolve().parent / "semantic_reaudit_v2/status.json").read_text(encoding="utf-8"))
                filename = next(card["card"] for card in status["cards"] if card["entry"] == entry)
                path = root / "sample_parse_cards_20261022/sample_parse_cards" / filename
            else:
                path = root / FILES[name]
            if sha(path) != expected:
                raise ValueError(f"latest journal surface hash mismatch: {name}")
    output = {
        "status": "valid",
        "technical_validation_only": True,
        "samples": len(data["library"]["samples"]),
        "features": len(library_features),
        "core_revisions": {name: len(history) for name, history in histories.items()},
        "journal_events": len(journal["events"]),
        "selected_events": events,
        "current_sample_hashes": {sample["entry"]: sample_sha256(sample) for sample in data["library"]["samples"]} if args.sample else None,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": "valid", "core_revisions": output["core_revisions"], "journal_events": len(journal["events"]), "selected_events": len(events)}, indent=2))


if __name__ == "__main__":
    main()
