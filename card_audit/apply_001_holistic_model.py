#!/usr/bin/env python3
"""Apply the reviewed holistic diagnostic model for card 001."""

import argparse
import collections
import copy
import csv
import hashlib
import html
import json
import re
import statistics
from pathlib import Path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(feature):
    return feature["entry"], tuple(feature.get("mention_ids", [])), feature["wavelength"], feature["feature_type"]


def quartiles(values):
    if len(values) == 1:
        return values[0], values[0], values[0]
    q = statistics.quantiles(values, n=4, method="inclusive")
    return q[0], statistics.median(values), q[2]


def metric(cluster, prefix, values):
    if not values:
        for suffix in ["med", "p25", "p75"]:
            cluster.pop(f"{prefix}_{suffix}", None)
        return
    q25, med, q75 = quartiles(values)
    cluster[f"{prefix}_p25"] = round(q25, 4)
    cluster[f"{prefix}_med"] = round(med, 4)
    cluster[f"{prefix}_p75"] = round(q75, 4)


def recompute_cluster(group_name, cluster, semantic_entries):
    candidates = [
        feature for feature in semantic_entries
        if feature["entry"] in cluster["entries"] and group_name in feature.get("groups", [])
        and feature["status"] == "ok" and feature["feature_type"] == "band" and feature.get("polarity") == "present"
        and abs(feature["wavelength"] - cluster["center"]) <= 0.02
    ]
    cluster["n"] = len(candidates)
    cluster["domains"] = dict(collections.Counter(feature["spectral_domain"] for feature in candidates))
    modifiers = sorted({modifier for feature in candidates for modifier in feature.get("modifiers", [])})
    cluster["mods"] = modifiers
    cluster["mods_counts"] = {modifier: sum(modifier in feature.get("modifiers", []) for feature in candidates) for modifier in modifiers}
    metric(cluster, "depth", [feature["vector"]["depth"] for feature in candidates if feature.get("vector", {}).get("depth") is not None])
    metric(cluster, "width", [feature["vector"]["width"] for feature in candidates if feature.get("vector", {}).get("width") is not None])
    metric(cluster, "ratio", [feature["vector"]["ratio"] for feature in candidates if feature.get("vector", {}).get("ratio") is not None])
    for key, vector_key in [("left_val_med", "left_val"), ("cr_offset_med", "center_offset_cr")]:
        values = [feature["vector"][vector_key] for feature in candidates if feature.get("vector", {}).get(vector_key) is not None]
        if values:
            cluster[key] = round(statistics.median(values), 4)
        else:
            cluster.pop(key, None)
    return len(candidates)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    model = json.loads(args.model.read_text(encoding="utf-8"))
    if model["review_status"] != "reviewed_against_source":
        raise ValueError("diagnostic model has not been reviewed against source")
    entry = model["entry"]
    root = args.root
    paths = {
        "library": root / "sample_parse_library.json", "band": root / "band_kb.json",
        "semantic": root / "semantic_feature_table.json", "semantic_csv": root / "semantic_feature_table.csv",
        "ledger": root / "parse_review_ledger.csv", "groups": root / "group_rules_v3.json",
        "group_meta": root / "group_rules_v3_meta.json",
        "card": root / "sample_parse_cards_20261022" / "sample_parse_cards" / model["card"],
    }
    before = {name: sha(path) for name, path in paths.items()}
    library = json.loads(paths["library"].read_text(encoding="utf-8"))
    band = json.loads(paths["band"].read_text(encoding="utf-8"))
    semantic = json.loads(paths["semantic"].read_text(encoding="utf-8"))
    groups = json.loads(paths["groups"].read_text(encoding="utf-8"))
    group_meta = json.loads(paths["group_meta"].read_text(encoding="utf-8"))
    sample = next(sample for sample in library["samples"] if sample["entry"] == entry)
    feature = next(feature for feature in sample["features"] if feature["uid"] == "F003")
    if feature["feature_type"] != "band" or feature["attributions"] != ["halloysite"]:
        raise ValueError("unexpected F003 starting state")
    old_identity = identity(feature)
    band_feature = next(feature for feature in band["expert_entries"] if identity(feature) == old_identity)
    semantic_feature = next(feature for feature in semantic["entries"] if identity(feature) == old_identity)
    fm = model["feature_models"]["F003"]
    for target in [feature, band_feature, semantic_feature]:
        target["feature_type"] = fm["feature_type"]
        target["value_kind"] = fm["value_kind"]
        target["role"] = fm["role"]
        target["attributions"] = []
        target["comparison_targets"] = copy.deepcopy(fm["comparison_targets"])
        target["shape_notes"] = copy.deepcopy(fm["shape_notes"])
        target["diagnostic_cautions"] = copy.deepcopy(fm["diagnostic_cautions"])
        target["semantic"] = fm["semantic"]
        target["computed_semantic"] = fm["computed_semantic"]
    band_feature["feature_types"] = ["feature_region"]
    semantic["meta"]["stats"]["feature_types_ok"] = dict(collections.Counter(feature["feature_type"] for feature in semantic["entries"] if feature["status"] == "ok"))
    semantic["meta"]["stats"]["feature_types_all"] = dict(collections.Counter(feature["feature_type"] for feature in semantic["entries"]))
    semantic["meta"]["stats"]["with_modifiers"] = sum(bool(feature.get("modifiers")) for feature in semantic["entries"])
    band["corpus_stats"]["feature_types"] = dict(collections.Counter(feature["feature_type"] for feature in band["expert_entries"]))

    with paths["semantic_csv"].open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream)); fields = list(rows[0].keys())
    for row in rows:
        if row["entry"] == entry and float(row["wavelength"]) == 2.2:
            row["feature_type"] = "feature_region"
            row["semantic"] = fm["semantic"]
    with paths["ledger"].open(encoding="utf-8-sig", newline="") as stream:
        ledger = list(csv.DictReader(stream)); ledger_fields = list(ledger[0].keys())
    for row in ledger:
        if row["entry"] == entry and row["uid"] == "F003":
            row["feature_type"] = "feature_region"
            row["expert_attributions"] = ""
            row["expert_semantic"] = fm["semantic"]
            row["computed_semantic"] = fm["computed_semantic"]

    cluster_results = []
    for group_name, data in groups.items():
        for cluster in data["features"]:
            if entry in cluster["entries"] and abs(cluster["center"] - 2.2) <= 0.02:
                before_cluster = copy.deepcopy(cluster)
                cluster["entries"] = [value for value in cluster["entries"] if value != entry]
                n_after = recompute_cluster(group_name, cluster, semantic["entries"])
                cluster_results.append({"group": group_name, "center": cluster["center"], "n_before": before_cluster["n"], "n_after": n_after, "before": before_cluster, "after": copy.deepcopy(cluster)})
    expected = {("白云母 muscovite", 2.2): 7, ("明矾石 alunite", 2.2005): 1, ("高岭石 kaolinite", 2.2): 5}
    actual = {(item["group"], item["center"]): item["n_after"] for item in cluster_results}
    if actual != expected:
        raise ValueError(f"unexpected cluster recomputation: {actual} != {expected}")
    input_rows = [feature for feature in semantic["entries"] if feature["status"] == "ok" and feature["feature_type"] == "band" and feature.get("polarity") == "present"]
    group_meta["groups"] = len(groups)
    group_meta["features"] = sum(len(data["features"]) for data in groups.values())
    group_meta["input_rows"] = len(input_rows)
    group_meta["spectral_domains"] = dict(collections.Counter(feature["spectral_domain"] for feature in input_rows))
    group_meta["built"] = "2026-10-26"
    if group_meta["input_rows"] != 934 or group_meta["features"] != 579:
        raise ValueError("unexpected group metadata after F003 reclassification")

    text = paths["card"].read_text(encoding="utf-8")
    original = text
    start = text.find('<tr data-fk="F003"'); end = text.find("</tr>", start)
    if start < 0 or end < 0:
        raise ValueError("F003 card row not found")
    parts = text[start:end].split("</td>")
    if len(parts) != 9:
        raise ValueError("unexpected F003 cell count")
    parts[1] = "<td>feature_region"
    parts[3] = '<td><span class="badge" data-s="S01" onclick="event.stopPropagation();hlSent(\'S01\')">S01</span>'
    content = html.escape(fm["semantic"])
    content += ' <span class="badge" style="background:#fdf6e3" title="区域光谱形态比较，不是物相归属" data-shape="resembles_halloysite">形似halloysite</span>'
    content += ' <span class="badge" style="background:#fff3cd" title="区域相似性不是独立物相鉴定" data-caution="similarity_not_phase_assignment">区域相似，非独立物相鉴定</span>'
    parts[4] = "<td>" + content
    parts[5] = "<td>" + html.escape(fm["computed_semantic"])
    text = text[:start] + "</td>".join(parts) + text[end:]
    for pattern, expected_count in [
        (r'<line id="seg-F003"[^>]*/>', 1), (r'<text id="lab-F003"[^>]*>.*?</text>', 1),
        (r'<div style="font-size:12px" data-fk="F003"[^>]*>.*?</div>', 1),
    ]:
        text, count = re.subn(pattern, "", text)
        if count != expected_count:
            raise ValueError(f"F003 control removal failed: {pattern}")
    for side in ["L", "R"]:
        text, count = re.subn(r'<circle id="h-F003-' + side + r'"[^>]*/>', "", text)
        if count != 1:
            raise ValueError(f"F003 handle removal failed: {side}")
    handle_match = re.search(r"^var HANDLES = (.*);$", text, re.MULTILINE)
    handles = json.loads(handle_match.group(1))
    if handles.pop("F003", None) is None or set(handles) != {"F001", "F002"}:
        raise ValueError("unexpected HANDLES after F003 removal")
    text = text[:handle_match.start()] + "var HANDLES = " + json.dumps(handles, separators=(",", ":")) + ";" + text[handle_match.end():]
    for variable in ["SPECTRA", "BOUNDS"]:
        pattern = re.compile(r"^var " + variable + r" = .*;$", re.MULTILINE)
        if pattern.findall(text) != pattern.findall(original):
            raise ValueError(f"spectrum/bounds changed: {variable}")
    if args.apply:
        paths["library"].write_text(json.dumps(library, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        paths["band"].write_text(json.dumps(band, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        paths["semantic"].write_text(json.dumps(semantic, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        with paths["semantic_csv"].open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n"); writer.writeheader(); writer.writerows(rows)
        with paths["ledger"].open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=ledger_fields, lineterminator="\n"); writer.writeheader(); writer.writerows(ledger)
        paths["groups"].write_text(json.dumps(groups, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        paths["group_meta"].write_text(json.dumps(group_meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        paths["card"].write_text(text, encoding="utf-8", newline="")
    after = {name: sha(path) for name, path in paths.items()}
    report = {
        "mode": "applied" if args.apply else "dry-run", "date": "2026-10-26", "entry": entry,
        "model": str(args.model), "review_status": model["review_status"],
        "changed_files": [name for name in paths if before[name] != after[name]],
        "sha256_before": before, "sha256_after": after,
        "feature_type_counts_ok": semantic["meta"]["stats"]["feature_types_ok"],
        "group_input_rows": group_meta["input_rows"], "group_clusters": group_meta["features"],
        "handles_after": sorted(handles), "cluster_results": cluster_results,
        "whole_diagnosis": model["whole_diagnosis"],
        "notes": [
            "F003 remains an observed 2.2 µm absorption region, but is not assigned to halloysite as a discrete band or confirmed phase.",
            "F001/F002 strong alunite evidence, all vectors, SPECTRA and BOUNDS are unchanged.",
            "Three affected clusters are recomputed from their remaining feature rows; no empty cluster is created.",
            "The muscovite 2.2 cluster's historical n=15 was inconsistent with only 8 actual pre-change feature rows; it is rebuilt to the correct 7 after F003 becomes feature_region.",
            "band_quote_viz and historical ZIP/SHA256SUMS are not regenerated.",
        ],
    }
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"mode": report["mode"], "changed_files": report["changed_files"], "handles": report["handles_after"], "group_input_rows": report["group_input_rows"], "clusters": [{"group": item["group"], "center": item["center"], "n_after": item["n_after"]} for item in cluster_results]}, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
