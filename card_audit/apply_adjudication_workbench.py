#!/usr/bin/env python3
"""Deploy the schema-3 expert adjudication workbench to all static cards."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from adjudication_common import drop_json_variable, endpoint_capabilities, js_json, json_variable, review_baseline
from apply_B030_reaudit import risk_cell
from atomic_writes import atomic_write_many, writer_lock

COMMON_START = "var W=780,H=300,ML=46,MR=10,MT=12,MB=26;"
EXTERNAL_TAG_RUN = re.compile(r'(?:<script src="/static/wb/(?:core|chart|verdict)\.js(?:\?v=[0-9a-f]+)?"></script>)+')


def external_card_text(original, variables, external_tags):
    """Replace the workbench block, removing old external tags regardless of version."""
    marker_at = original.find('<script src="/static/wb/core.js')
    if marker_at >= 0:
        close = original.rfind("</script>", 0, marker_at)
        if close < 0:
            raise ValueError("external script close missing")
        head = original[:close]
        tail = EXTERNAL_TAG_RUN.sub("", original[marker_at:], count=1)
    else:
        wb_start = original.find(COMMON_START)
        if wb_start < 0:
            raise ValueError("common script start missing")
        close = original.find("</script>", wb_start)
        if close < 0:
            raise ValueError("common script end missing")
        head = original[:wb_start]
        tail = original[close + len("</script>"):]
    for name in ("ENDPOINT_CAPABILITIES", "REVIEW_BASELINE", "CARD_INDEX", "FEATURE_INTERVALS", "FEATURE_STATUSES", "FEATURE_POLARITIES"):
        head = drop_json_variable(head, name)
    return head + variables + "</script>" + external_tags + tail



def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def region_interval(feature):
    interval = feature.get("interval")
    if interval is None:
        vector = feature.get("vector") or {}
        if vector.get("method") == "trend":
            interval = [vector.get("start"), vector.get("end")]
    return interval if isinstance(interval, list) and len(interval) == 2 else None


def run(args):
    root = args.root.resolve()
    common = args.common.resolve()
    common_text = common.read_text(encoding="utf-8")
    external_tags = ""
    if args.external:
        workbench = common.with_name("workbench")
        module_names = ("core.js", "chart.js", "verdict.js")
        missing = [name for name in module_names if not (workbench / name).exists()]
        if missing:
            raise ValueError(f"workbench modules missing: {missing}")
        version = hashlib.sha256(b"".join((workbench / name).read_bytes() for name in module_names)).hexdigest()[:16]
        external_tags = "".join(f'<script src="/static/wb/{name}?v={version}"></script>' for name in module_names)
    elif not common_text.startswith(COMMON_START) or "function verdictPayload()" not in common_text:
        raise ValueError("common script is not the schema-3 adjudication workbench")
    card_dir = root / "sample_parse_cards_20261022/sample_parse_cards"
    cards = sorted(card_dir.glob("[0-9][0-9][0-9]_*.html"))
    if len(cards) != 415:
        raise ValueError(f"expected 415 cards, got {len(cards)}")
    library = json.loads((root / "sample_parse_library.json").read_text(encoding="utf-8"))
    samples = {sample["entry"]: sample for sample in library["samples"]}
    status = json.loads(args.status.read_text(encoding="utf-8"))
    card_map = {card["entry"]: card["card"] for card in status["cards"]}
    import csv
    with (root / "parse_review_ledger.csv").open(encoding="utf-8-sig", newline="") as stream:
        ledger_rows = list(csv.DictReader(stream))
    journal_path = root / "expert_adjudications.json"
    journal = json.loads(journal_path.read_text(encoding="utf-8")) if journal_path.exists() else {"events": []}
    latest_review = {}
    for event in journal.get("events", []):
        if event.get("event_type") == "adjudication":
            latest_review[event["sample"]] = {
                "verdict": event.get("verdict"),
                **(event.get("review") or {}),
            }
    card_index = [{"file": filename, "entry": entry, "groups": samples[entry].get("groups") or [], "features": len(samples[entry].get("features") or []), "risk": risk_cell(ledger_rows, entry)} for entry, filename in sorted(card_map.items(), key=lambda item: item[1])]
    feature_intervals = {entry: {feature["uid"]: region_interval(feature) for feature in samples[entry].get("features", [])
                                 if feature.get("value_kind") == "range_interval" and region_interval(feature) is not None}
                         for entry in card_map}
    feature_statuses = {entry: {feature["uid"]: feature["status"] for feature in samples[entry].get("features", [])}
                        for entry in card_map}
    feature_polarities = {entry: {feature["uid"]: feature.get("polarity") for feature in samples[entry].get("features", [])}
                          for entry in card_map}
    paths = [common] + cards
    before = {str(path): sha(path) for path in paths}
    writes = {}
    for path in cards:
        original = path.read_text(encoding="utf-8")
        start = original.find(COMMON_START)
        if start < 0 and not args.external:
            raise ValueError(f"common script start missing: {path.name}")
        end = original.find("</script>", start) if start >= 0 else -1
        if end < 0 and not args.external:
            raise ValueError(f"common script end missing: {path.name}")
        prefix = original[:start] if start >= 0 else ""
        suffix = original[end:] if end >= 0 else ""
        entry = next((name for name, filename in card_map.items() if filename == path.name), None)
        if entry is None:
            raise ValueError(f"card has no sample mapping: {path.name}")
        sample = samples[entry]
        handles = json_variable(original, "HANDLES")
        history = library.get("version_control", {}).get("history", [])
        source_ids = [item["change_id"] for item in history if item.get("source_sample") == entry]
        source_change_id = source_ids[-1] if source_ids else None
        export_revision = max([item.get("source_export_revision", 0) for item in history if item.get("source_sample") == entry] or [0])
        baseline = review_baseline(sample, ledger_rows, original, source_change_id, latest_review.get(entry), source_export_revision=export_revision)
        capabilities = endpoint_capabilities(sample, handles)
        for name in ("ENDPOINT_CAPABILITIES", "REVIEW_BASELINE", "CARD_INDEX", "FEATURE_INTERVALS", "FEATURE_STATUSES", "FEATURE_POLARITIES"):
            prefix = drop_json_variable(prefix, name)
        variables = (
            "var FEATURE_POLARITIES = " + js_json(feature_polarities[entry]) + ";\n"
            + "var FEATURE_STATUSES = " + js_json(feature_statuses[entry]) + ";\n"
            + "var FEATURE_INTERVALS = " + js_json(feature_intervals[entry]) + ";\n"
            + "var CARD_INDEX = " + js_json(card_index) + ";\n"
            + "var ENDPOINT_CAPABILITIES = " + js_json(capabilities) + ";\n"
            + "var REVIEW_BASELINE = " + js_json(baseline) + ";\n"
        )
        if args.external:
            text = external_card_text(original, variables, external_tags)
        else:
            text = prefix + variables + common_text + suffix
        text = text.replace("实时端点读数取库存 band_pos 最近的显示采样点，避免误选连续统端点或邻带；表格库存向量与当前显示光谱/端点实时值属于不同计算层。", "实时读数以端点直线为连续统，采用反射率/连续统的比值法去除连续统；min(CR) 与 depth(CR) 均取连续统去除后光谱。")
        text = re.sub(r'(<meta name="parse-card-template" content=")interaction-v[^"]+(">)', r"\1interaction-v3\2", text)
        for variable in ("SPECTRA", "HANDLES", "BOUNDS"):
            if json_variable(original, variable) != json_variable(text, variable):
                raise ValueError(f"{variable} changed on {path.name}")
        if text != original:
            writes[path] = text
    if common_text != common.read_text(encoding="utf-8"):
        raise ValueError("common script changed during deployment")
    after = {str(path): hashlib.sha256(writes[path].encode("utf-8")).hexdigest() if path in writes else before[str(path)] for path in paths}
    if args.expect_deployment:
        expected = json.loads(args.expect_deployment.read_text(encoding="utf-8"))
        if expected.get("mode") != "dry-run" or expected.get("scientific_content_changed") is not False:
            raise ValueError("expected deployment manifest is not a scientific-content-preserving dry-run")
        if expected.get("common_sha256") != before[str(common)] or expected.get("cards") != len(cards):
            raise ValueError("deployment manifest does not match the current workbench or card count")
        if expected.get("sha256_before") != before:
            raise ValueError("stale deployment baseline: a card or the workbench changed after dry-run")
        if expected.get("sha256_after") != after:
            raise ValueError("deployment output differs from the reviewed dry-run manifest")
    first_original = cards[0].read_text(encoding="utf-8")
    embedded_start = first_original.find(COMMON_START)
    embedded_end = first_original.find("</script>", embedded_start)
    if embedded_start < 0 or embedded_end < 0:
        if not args.external:
            raise ValueError("cannot content-address the previous embedded script")
        previous_embedded_sha256 = None
    else:
        previous_embedded_sha256 = hashlib.sha256(first_original[embedded_start:embedded_end].encode("utf-8")).hexdigest()
    if args.apply:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        pending = {"mode": "apply_pending", "stage": "expert_adjudication_workbench_v3",
                   "previous_embedded_sha256": previous_embedded_sha256,
                   "common_sha256": before[str(common)], "import_verdict_sha256": sha(common.with_name("import_verdict.py")),
                   "sha256_before": before, "sha256_after": after}
        args.report.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        atomic_write_many(writes)
        if {str(path): sha(path) for path in paths} != after:
            raise ValueError("post-write hash mismatch")
    report = {
        "mode": "applied" if args.apply else "dry-run",
        "stage": "expert_adjudication_workbench_v3",
        "cards": len(cards),
        "files_changed": len(writes),
        "scientific_content_changed": False,
        "previous_embedded_sha256": previous_embedded_sha256,
        "common_sha256": before[str(common)],
        "import_verdict_sha256": sha(common.with_name("import_verdict.py")),
        "capabilities": {
            "sample_verdicts": ["agreed", "corrected", "excluded", "needs_review"],
            "feature_verdicts": True,
            "structured_review_provenance": True,
            "computed_semantic": "derived_read_only",
            "repeat_export": "same_state_reuses_revision",
            "integrated_card_index": {"cards": len(card_index), "offline_navigation": True, "unwritten_change_warning": True},
        },
        "sha256_before": before,
        "sha256_after": after,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"mode": report["mode"], "cards": len(cards), "files_changed": len(writes)}, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--common", type=Path, required=True)
    parser.add_argument("--status", type=Path, default=Path(__file__).resolve().parent / "semantic_reaudit_v2/status.json")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--external", action="store_true", help="serve workbench modules from /static/wb/ instead of inlining")
    parser.add_argument("--expect-deployment", type=Path, help="require exact before/after hashes from a reviewed dry-run manifest")
    args = parser.parse_args()
    with writer_lock(args.root.resolve()):
        run(args)


if __name__ == "__main__":
    main()
