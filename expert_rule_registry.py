#!/usr/bin/env python3
"""Validate and summarize the project's expert-derived spectral rule registry.

The registry is a read-only knowledge asset. It does not execute scientific
writeback, and implementation status is kept separate from expert endorsement.
"""
import argparse
import collections
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REQUIRED = ("id", "title", "status", "source", "required_evidence", "forbidden_inference", "implementation", "writeback_eligible")


def load_registry(path=ROOT / "expert_rules.json"):
    registry = json.loads(Path(path).read_text(encoding="utf-8"))
    if registry.get("schema") != "expert-spectral-rules/1.0":
        raise ValueError("unsupported expert rule schema")
    rules = registry.get("rules")
    if not isinstance(rules, list) or not rules:
        raise ValueError("expert rule registry is empty")
    ids = [rule.get("id") for rule in rules]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate expert rule identifiers")
    for rule in rules:
        missing = [key for key in REQUIRED if key not in rule]
        if missing:
            raise ValueError(f"{rule.get('id')}: missing fields {missing}")
        if rule["writeback_eligible"] is not False:
            raise ValueError(f"{rule['id']}: expert rules cannot enable automatic writeback")
        if not rule["required_evidence"] or not rule["source"]:
            raise ValueError(f"{rule['id']}: source and required evidence are mandatory")
    return registry


def summarize(registry):
    rules = registry["rules"]
    return {
        "schema": registry["schema"],
        "rule_count": len(rules),
        "status_counts": dict(sorted(collections.Counter(rule["status"] for rule in rules).items())),
        "writeback_eligible_objects": 0,
        "goethite_progressive_boundary": next(rule for rule in rules if rule["id"] == "layered_transmission_goethite")["progressive"],
        "narrowing_priority_withdrawn": next(rule for rule in rules if rule["id"] == "overlap_separation_cobalt")["narrowing_priority_withdrawn"],
        "non_claims": registry.get("non_claims", []),
        "boundary": "The registry records expert-given and replay-supported rules. It does not prove attribution accuracy or full implementation.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=ROOT / "expert_rules.json")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    registry = load_registry(args.registry)
    summary = summarize(registry)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    (out / "rules.json").write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
