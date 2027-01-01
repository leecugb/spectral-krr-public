#!/usr/bin/env python3
"""Compare card and official-record proposition evaluations without merging them."""
import argparse
import hashlib
import json
from pathlib import Path


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--card", type=Path, required=True)
    parser.add_argument("--official", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    card_eval_path = args.card / "evaluations.json"
    official_eval_path = args.official / "evaluations.json"
    card_sensitivity_path = args.card / "sensitivity.json"
    official_sensitivity_path = args.official / "sensitivity.json"
    card = json.loads(card_eval_path.read_text(encoding="utf-8"))
    official = json.loads(official_eval_path.read_text(encoding="utf-8"))
    card_map = {(item["identity"]["entry"], item["identity"]["uid"]): item for item in card}
    official_map = {(item["identity"]["entry"], item["identity"]["uid"]): item for item in official}
    if card_map.keys() != official_map.keys():
        raise ValueError("card/official proposition identities differ")
    rows = []
    for key in sorted(card_map):
        left = card_map[key]
        right = official_map[key]
        record_rows = []
        left_records = {record["record"]: record for record in left["evaluation"].get("records", [])}
        right_records = {record["record"]: record for record in right["evaluation"].get("records", [])}
        for record in sorted(left_records.keys() & right_records.keys()):
            a = left_records[record]
            b = right_records[record]
            if "depth" not in a or "depth" not in b:
                continue
            record_rows.append({
                "record": record, "sensor": a.get("sensor"),
                "card_depth": a["depth"], "official_depth": b["depth"],
                "card_band_pos": a.get("band_pos"), "official_band_pos": b.get("band_pos"),
                "card_depth_floor": a.get("depth_floor"), "official_depth_floor": b.get("depth_floor"),
                "state_unchanged": a.get("status") == b.get("status") and a.get("position_compatible") == b.get("position_compatible"),
            })
        rows.append({
            "entry": key[0], "uid": key[1],
            "card_state": left["evaluation"]["state"],
            "official_state": right["evaluation"]["state"],
            "state_unchanged": left["evaluation"]["state"] == right["evaluation"]["state"],
            "records": record_rows,
        })
    card_sensitivity = json.loads(card_sensitivity_path.read_text(encoding="utf-8"))
    official_sensitivity = json.loads(official_sensitivity_path.read_text(encoding="utf-8"))
    card_unstable = sorted((item["identity"]["entry"], item["identity"]["uid"]) for item in card_sensitivity if not item["stable_within_grid"])
    official_unstable = sorted((item["identity"]["entry"], item["identity"]["uid"]) for item in official_sensitivity if not item["stable_within_grid"])
    summary = {
        "schema": "proposition-source-comparison/1.0",
        "card_evaluations_sha256": sha256(card_eval_path),
        "official_evaluations_sha256": sha256(official_eval_path),
        "card_sensitivity_sha256": sha256(card_sensitivity_path),
        "official_sensitivity_sha256": sha256(official_sensitivity_path),
        "propositions": len(rows),
        "default_state_unchanged": sum(row["state_unchanged"] for row in rows),
        "default_state_changed": sum(not row["state_unchanged"] for row in rows),
        "card_unstable": card_unstable,
        "official_unstable": official_unstable,
        "newly_unstable_on_official_records": sorted(set(official_unstable) - set(card_unstable)),
        "rows": rows,
        "boundary": "Comparison of two input representations under the same evaluator semantics. It is not an accuracy assessment or geometry migration.",
    }
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in summary.items() if key != "rows"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
