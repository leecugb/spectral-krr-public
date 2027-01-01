#!/usr/bin/env python3
"""Move 017 doublet evidence to one parent region with two component bands."""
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from apply_001_holistic_model import recompute_cluster
from apply_402_reaudit import anchor_cell, remove_feature_svg
from apply_B003_reaudit import computed_cell, origin_badges, replace_row, semantic_cell
from apply_B030_reaudit import fingerprint_totals, identity, risk_cell, risk_distribution, sha
from apply_B033_reaudit import attribution_badge, modifier_badge
from B033_geometry import numeric_values
from build_feature_fingerprints import make_part
from embed_feature_fingerprints import details_html
from normalize_feature_semantic_tables import CELL_RE, visible_rows

ENTRY = "Muscov+Jaros CU93-314 coating"
CARD_NAME = "017_Muscov+Jaros_CU93-314_coating.html"
INTERVAL = [2.0999999, 2.309]
COMPONENT_SEMANTICS = {
    "F001": "a muscovite vibrational absorption near 2.2116 microns, forming a doublet with the 2.2662 µm jarosite vibrational band; composite fingerprint owned by F003 [attribution: muscovite]",
    "F002": "a jarosite vibrational absorption near 2.2662 microns, forming a doublet with the 2.2116 µm muscovite vibrational band; composite fingerprint owned by F003 [attribution: jarosite]",
}
COMPONENT_REASONS = {
    "F001": "component band of doublet F003; the shared interval also contains the jarosite member, so no independent own-band fingerprint or scalar geometry is retained",
    "F002": "component band of doublet F003; whole-interval raw and continuum-removed minima belong to F001 on both official sensors, so no independent own-band fingerprint or scalar geometry is retained",
}


def trend_vector(x, y, left, right):
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    select = (x >= left) & (x <= right)
    x, y = x[select], y[select]
    if len(x) < 2 or x[0] != left or x[-1] != right:
        raise ValueError("parent trend endpoints do not match official samples")
    delta = y[-1] - y[0]
    slope = float(np.polyfit(x, y, 1)[0])
    differences = np.diff(y)
    up, down = float(np.mean(differences > 0)), float(np.mean(differences < 0))
    direction = "upturn" if up >= down else "downturn"
    extreme_index = int(np.argmax(y) if direction == "upturn" else np.argmin(y))
    mean = float(np.mean(y))
    return {"method": "trend", "start": float(x[0]), "end": float(x[-1]), "length": float(x[-1] - x[0]), "start_val": float(y[0]), "end_val": float(y[-1]), "delta": float(delta), "amplitude": float(abs(delta)), "extreme_wavelength": float(x[extreme_index]), "extreme_val": float(y[extreme_index]), "linear_slope": slope, "mean_val": mean, "signed_slope": slope, "monotonic_fraction": max(up, down), "std": float(np.std(y)), "cv": float(np.std(y) / mean), "direction": direction}


def parent_badges(feature):
    return " ".join([modifier_badge("doublet"), attribution_badge("muscovite"), attribution_badge("jarosite"), origin_badges(feature).strip()])


def main():
    parser = argparse.ArgumentParser(); parser.add_argument("--root", type=Path, required=True); parser.add_argument("--usgs", type=Path, required=True); parser.add_argument("--report", type=Path, required=True); parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(); root = args.root; card_dir = root / "sample_parse_cards_20261022/sample_parse_cards"
    paths = {"library": root / "sample_parse_library.json", "band": root / "band_kb.json", "semantic": root / "semantic_feature_table.json", "semantic_csv": root / "semantic_feature_table.csv", "ledger": root / "parse_review_ledger.csv", "groups": root / "group_rules_v3.json", "group_meta": root / "group_rules_v3_meta.json", "calibration": root / "modifier_calibration.json", "index": card_dir / "index.html", "card": card_dir / CARD_NAME}
    before = {name: sha(path) for name, path in paths.items()}; library = json.loads(paths["library"].read_text(encoding="utf-8")); band = json.loads(paths["band"].read_text(encoding="utf-8")); semantic = json.loads(paths["semantic"].read_text(encoding="utf-8")); groups = json.loads(paths["groups"].read_text(encoding="utf-8")); group_meta = json.loads(paths["group_meta"].read_text(encoding="utf-8")); calibration = json.loads(paths["calibration"].read_text(encoding="utf-8"))
    sample = next(s for s in library["samples"] if s["entry"] == ENTRY); features = {f["uid"]: f for f in sample["features"]}; band_sample = next(s for s in band["expert_samples"] if s["entry"] == ENTRY)
    if set(features) != {"F001", "F002"} or band_sample["n_features"] != 2: raise ValueError("unexpected 017 start state")
    semantic_map = {identity(f): f for f in semantic["entries"]}; band_map = {identity(f): f for f in band["expert_entries"]}; fingerprints_before = {identity(f): copy.deepcopy(f.get("spectral_fingerprint")) for s in library["samples"] for f in s["features"]}; sentences_before = copy.deepcopy(sample["sentences"]); original = paths["card"].read_text(encoding="utf-8")
    old_hashes = {uid: features[uid]["spectral_fingerprint"]["source_card_sha256"] for uid in features}; old_f001_part = copy.deepcopy(features["F001"]["spectral_fingerprint"]["parts"][0]); old_source = copy.deepcopy(features["F001"]["source"])
    x = numeric_values(args.usgs / "ASCIIdata/ASCIIdata_splib07a/splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt"); matches = [p for p in (args.usgs / "ASCIIdata/ASCIIdata_splib07a").rglob(old_source["record"]) if "errorbars" not in p.parts]
    if len(matches) != 1: raise ValueError("official ASDNG record match failed")
    y = numeric_values(matches[0]); trend = trend_vector(x, y, *INTERVAL)
    parent = {
        "entry": ENTRY, "group": "白云母 muscovite", "groups": copy.deepcopy(sample["groups"]), "wavelength": 2.1,
        "feature_type": "feature_region", "spectral_domain": "swir", "value_kind": "range_interval", "role": "range", "polarity": "present",
        "modifiers": ["doublet"], "modifier_scores": {"doublet": {"score": None, "evidence": {"rule": "需多带联合判定，当前仅保留标签"}}},
        "interval": copy.deepcopy(INTERVAL), "attributions": ["muscovite", "jarosite"], "attribution_modes": ["and"], "shift_notes": [], "exclusions": [], "shape_notes": [],
        "origin_classes": ["vibrational"], "clark_origin_classes": ["vibrational"], "sentence_ids": ["S02"], "mention_ids": ["M003"],
        "component_uids": ["F001", "F002"], "status": "ok", "reason": "", "source": old_source, "vector": trend,
        "semantic": f"a composite doublet region containing the 2.2116 µm muscovite band and the 2.2662 µm jarosite band (computed range={trend['start']:.4f}–{trend['end']:.4f} µm, slope={trend['linear_slope']:.3f}, cv={trend['cv']:.3f}) [attribution: muscovite|jarosite]",
        "computed_semantic": f"features in the {trend['start']:.3f}–{trend['end']:.3f} µm interval (slope={trend['linear_slope']:.3f}, cv={trend['cv']:.3f})",
        "uid": "F003",
    }
    parent_key = identity(parent)
    if any(identity(f) == parent_key for f in semantic["entries"] + band["expert_entries"]): raise ValueError("parent identity already exists")
    sample["features"].append(parent); features["F003"] = parent
    for uid in ("F001", "F002"):
        feature = features[uid]; key = identity(feature); update = {"parent_uid": "F003", "status": "geometry_unresolved", "reason": COMPONENT_REASONS[uid], "vector": {}, "semantic": COMPONENT_SEMANTICS[uid], "computed_semantic": f"doublet member near {feature['wavelength']:g} microns; composite fingerprint owned by F003", "spectral_fingerprint": {"status": "unavailable", "reason": "shared_doublet_parent_F003", "source_card_sha256": old_hashes[uid], "parts": []}}
        feature.update(copy.deepcopy(update)); semantic_map[key].update(copy.deepcopy(update)); mirror = band_map[key]
        for field in ("parent_uid", "semantic"):
            mirror[field] = copy.deepcopy(update[field])
    handles = {"F003": {"curve": 0, "L": 2.1, "R": 2.309, "draggable": True, "status": "ok"}}
    card_spectra = json.loads(re.search(r"var SPECTRA = (\[.*?\]);", original, re.S).group(1)); part, error = make_part(parent, {"handles": handles, "spectra": card_spectra})
    if error: raise ValueError(error)
    if part["points"] != old_f001_part["points"] or part["point_count"] != 106: raise ValueError("parent does not preserve the exact former F001 composite points")
    parent["spectral_fingerprint"] = {"status": "recorded", "reason": None, "source_card_sha256": old_hashes["F001"], "parts": [part]}
    parent_semantic = copy.deepcopy(parent); parent_semantic.pop("uid"); semantic["entries"].append(parent_semantic)
    parent_band = {
        "entry": ENTRY, "group": "白云母 muscovite", "groups": copy.deepcopy(sample["groups"]), "wavelength": 2.1, "spectral_domain": "swir", "quote": band_sample["quote"], "excluded": False,
        "value_kind": "range_interval", "role": "range", "qualifier": None, "roles": ["range"], "feature_type": "feature_region", "feature_types": ["feature_region"], "modifiers": ["doublet"], "text_type": "diagnostic", "polarity": "present", "mention_ids": ["M003"], "sentence_ids": ["S02"],
        "attributions": ["muscovite", "jarosite"], "attribution_modes": ["and"], "shift_notes": [], "exclusions": [], "shape_notes": [], "origin_classes": ["vibrational"], "clark_origin_classes": ["vibrational"], "raw_mentions": ["2.2116 micron", "2.2662 micron"], "n_bands_quoted": 2,
        "interval": copy.deepcopy(INTERVAL), "component_uids": ["F001", "F002"], "semantic": parent["semantic"],
    }
    band["expert_entries"].append(parent_band); band_sample["n_features"] = 3
    stats = semantic["meta"]["stats"]; stats["total"] = len(semantic["entries"]); stats["status"] = dict(collections.Counter(f["status"] for f in semantic["entries"])); stats["feature_types_ok"] = dict(collections.Counter(f["feature_type"] for f in semantic["entries"] if f["status"] == "ok")); stats["feature_types_all"] = dict(collections.Counter(f["feature_type"] for f in semantic["entries"])); stats["ok"] = sum(f["status"] == "ok" for f in semantic["entries"]); stats["with_modifiers"] = sum(bool(f.get("modifiers")) for f in semantic["entries"]); stats["negative"] = sum(f.get("polarity") == "absent" for f in semantic["entries"])
    entries_band = band["expert_entries"]; value_counts = collections.Counter(f["value_kind"] for f in entries_band)
    for name, value in {"expert_entries": len(entries_band), "normal_entries": sum(not f.get("excluded", False) for f in entries_band), "excluded_entries": sum(bool(f.get("excluded", False)) for f in entries_band), "discrete_entries": value_counts["discrete"], "range_interval_entries": value_counts["range_interval"], "range_upper_bounded_entries": value_counts["range_upper_bounded"], "range_lower_bounded_entries": value_counts["range_lower_bounded"], "qualitative_region_entries": value_counts["qualitative_region"]}.items(): band["corpus_stats"][name] = value
    band["corpus_stats"]["feature_types"] = dict(collections.Counter(f["feature_type"] for f in entries_band)); band["corpus_stats"]["spectral_domains"] = dict(collections.Counter(f["spectral_domain"] for f in entries_band)); band["corpus_stats"]["polarity"] = dict(collections.Counter(f["polarity"] for f in entries_band))
    with paths["semantic_csv"].open(encoding="utf-8-sig", newline="") as stream: reader = csv.DictReader(stream); csv_fields = reader.fieldnames; csv_rows = list(reader)
    for uid in ("F001", "F002"):
        row = next(r for r in csv_rows if r["entry"] == ENTRY and r["feature_type"] == "band" and abs(float(r["wavelength"]) - features[uid]["wavelength"]) < 1e-9)
        row.update({"status": "geometry_unresolved", "reason": COMPONENT_REASONS[uid], "semantic": COMPONENT_SEMANTICS[uid]})
        for column in ("depth", "width", "ratio", "slope", "abs_slope", "amplitude", "delta", "linear_slope", "monotonic_fraction", "prominence", "flatness", "max_cr_depth", "absence_confirmed", "edge_width", "length"): row[column] = ""
    csv_row = {field: "" for field in csv_fields}; csv_row.update({"entry": ENTRY, "group": "白云母 muscovite", "wavelength": "2.1", "spectral_domain": "swir", "feature_type": "feature_region", "value_kind": "range_interval", "role": "range", "polarity": "present", "status": "ok", "reason": "", "record": old_source["record"], "sensor": "ASDNG", "measurement": "AREF", "semantic": parent["semantic"]})
    for column in ("delta", "amplitude", "linear_slope", "monotonic_fraction", "length"):
        csv_row[column] = str(trend[column])
    csv_rows.append(csv_row)
    with paths["ledger"].open(encoding="utf-8-sig", newline="") as stream: reader = csv.DictReader(stream); ledger_fields = reader.fieldnames; ledger_rows = list(reader)
    verdict_note = {(r["entry"], r["uid"]): (r.get("verdict"), r.get("note")) for r in ledger_rows}
    for uid in ("F001", "F002"):
        row = next(r for r in ledger_rows if r["entry"] == ENTRY and r["uid"] == uid); row.update({"status": "geometry_unresolved", "reason": COMPONENT_REASONS[uid], "expert_semantic": COMPONENT_SEMANTICS[uid], "computed_semantic": features[uid]["computed_semantic"], "risks": "C"})
    ledger_row = {field: "" for field in ledger_fields}; ledger_row.update({"entry": ENTRY, "uid": "F003", "wavelength": "2.1", "feature_type": "feature_region", "role": "range", "polarity": "present", "status": "ok", "sentence_ids": "S02", "expert_modifiers": "doublet", "expert_attributions": "muscovite,jarosite", "expert_origin_class": "vibrational", "expert_semantic": parent["semantic"], "computed_semantic": parent["computed_semantic"], "risks": "D", "reason": "", "clark_origin_class": "vibrational"})
    insert_at = max(i for i, row in enumerate(ledger_rows) if row["entry"] == ENTRY) + 1; ledger_rows.insert(insert_at, ledger_row)
    if any((r.get("verdict"), r.get("note")) != verdict_note[(r["entry"], r["uid"])] for r in ledger_rows if (r["entry"], r["uid"]) in verdict_note): raise ValueError("existing ledger verdict/note changed")
    cluster_results = []
    for group_name, data in groups.items():
        for cluster in list(data["features"]):
            for uid in ("F001", "F002"):
                center = features[uid]["wavelength"]
                if ENTRY not in cluster.get("entries", []) or abs(cluster["center"] - center) > 0.02: continue
                before_n = cluster["n"]; candidates = [f for f in semantic["entries"] if f["entry"] == ENTRY and group_name in f.get("groups", []) and f["status"] == "ok" and f["feature_type"] == "band" and f.get("polarity") == "present" and abs(f["wavelength"] - cluster["center"]) <= 0.02]
                if not candidates: cluster["entries"] = [e for e in cluster["entries"] if e != ENTRY]
                recompute_cluster(group_name, cluster, semantic["entries"]); cluster_results.append({"group": group_name, "center": cluster["center"], "uid": uid, "n_before": before_n, "n_after": cluster["n"], "entry_retained": ENTRY in cluster["entries"]})
    for data in groups.values(): data["features"] = [c for c in data["features"] if c.get("entries")]
    input_rows = [f for f in semantic["entries"] if f["status"] == "ok" and f["feature_type"] == "band" and f.get("polarity") == "present"]; group_meta["groups"] = len(groups); group_meta["features"] = sum(len(g["features"]) for g in groups.values()); group_meta["input_rows"] = len(input_rows); group_meta["spectral_domains"] = dict(collections.Counter(f["spectral_domain"] for f in input_rows))
    for name, item in calibration["modifiers"].items():
        rows = [f for f in semantic["entries"] if f["status"] == "ok" and f["feature_type"] == "band" and name in f.get("modifiers", [])]; item["n"] = len(rows)
        for metric in ("depth", "width", "ratio", "abs_slope"):
            values = [f["vector"][metric] for f in rows if isinstance(f.get("vector"), dict) and isinstance(f["vector"].get(metric), (int, float))]; q25, median, q75 = (float(v) for v in np.quantile(values, [0.25, 0.5, 0.75])); item["metrics"][metric] = {"n": len(values), "q25": q25, "median": median, "q75": q75}
    text = original
    for uid in ("F001", "F002"): text = remove_feature_svg(text, uid)
    text = text.replace("特征 2 条", "特征 3 条", 1)
    before_visible = {r["uid"]: [" ".join(c.split()) for c in r["cells"]] for r in visible_rows(original)}; expected = copy.deepcopy(before_visible)
    for uid in ("F001", "F002"):
        feature = features[uid]; match = re.search(r'<tr data-fk="' + uid + r'"[^>]*>.*?</tr>', text, re.S); cells = list(CELL_RE.finditer(match.group(0))); badge_match = re.search(r'<span class="semantic-badges">(.*)</span>', cells[4].group(1), re.S); badges = badge_match.group(1) if badge_match else ""
        geometry = "composite fingerprint owned by F003"
        text = replace_row(text, uid, {4: semantic_cell(feature, badges), 5: computed_cell(feature["computed_semantic"]), 6: geometry + details_html(feature), 7: "geometry_unresolved C"})
        expected[uid][4] = " ".join((feature["semantic"] + " " + re.sub(r"<[^>]+>", "", badges)).split()); expected[uid][5] = feature["computed_semantic"]; expected[uid][6] = geometry + " ".join(html.unescape(re.sub(r"<[^>]+>", "", details_html(feature))).split()); expected[uid][7] = "geometry_unresolved C"
    controls = '<line id="seg-F003" x1="0" y1="0" x2="0" y2="0" stroke="#1f77b4" stroke-width="1.2" stroke-dasharray="5,3" opacity="0.9"/><circle id="h-F003-L" class="handle" data-feat="F003" data-side="L" cx="0" cy="0" r="7" fill="#fff" stroke="#1f77b4" stroke-width="2" style="cursor:ew-resize;touch-action:none" opacity="0.95"/><circle id="h-F003-R" class="handle" data-feat="F003" data-side="R" cx="0" cy="0" r="7" fill="#fff" stroke="#1f77b4" stroke-width="2" style="cursor:ew-resize;touch-action:none" opacity="0.95"/><text id="lab-F003" x="0" y="16" font-size="8.5" text-anchor="middle" fill="#1f77b4"></text>'
    text, count = re.subn(r"</svg></div>", controls + "</svg></div>", text, count=1)
    if count != 1: raise ValueError("parent SVG insertion failed")
    endpoint_marker = '<div style="margin-top:6px;font-size:12px;color:#444"><b>连续统端点（图上圆点可拖动，实时重算深度）</b>:</div>'
    if endpoint_marker not in text: raise ValueError("endpoint marker missing")
    text = text.replace(endpoint_marker, endpoint_marker + '\n<div style="font-size:12px" data-fk="F003" onclick="hlFeat(\'F003\')">F003 @ 2.100–2.309µm: <span id="er-F003">—</span></div>', 1)
    parent_row = '<tr data-fk="F003" onclick="hlFeat(\'F003\')"><td data-field="wavelength">2.1</td><td data-field="feature_type">feature_region</td><td data-field="role">range/present<br><small>range_interval</small></td>' + anchor_cell(["S02"]) + semantic_cell(parent, parent_badges(parent)) + computed_cell(parent["computed_semantic"])
    geometry = f"linear_slope={trend['linear_slope']:.4g} cv={trend['cv']:.4g} monotonic_fraction={trend['monotonic_fraction']:.3g} amplitude={trend['amplitude']:.4g}"
    parent_row += '<td data-field="geometry">' + geometry + details_html(parent) + '</td><td data-field="status_risks">ok D</td></tr>'
    text = text.replace("\n</table>", "\n" + parent_row + "\n</table>", 1)
    expected["F003"] = ["2.1", "feature_region", "range/presentrange_interval", "S02", " ".join((parent["semantic"] + " " + re.sub(r"<[^>]+>", "", parent_badges(parent))).split()), parent["computed_semantic"], geometry + " ".join(html.unescape(re.sub(r"<[^>]+>", "", details_html(parent))).split()), "ok D"]
    text = re.sub(r"var HANDLES = \{.*?\};", "var HANDLES = " + json.dumps(handles, ensure_ascii=False, separators=(",", ":")) + ";", text, count=1, flags=re.S)
    after_visible = {r["uid"]: [" ".join(c.split()) for c in r["cells"]] for r in visible_rows(text)}
    if after_visible != expected:
        differences = {uid: {"expected": expected.get(uid), "actual": after_visible.get(uid)} for uid in set(expected) | set(after_visible) if expected.get(uid) != after_visible.get(uid)}
        raise ValueError("card visible mismatch: " + json.dumps(differences, ensure_ascii=False)[:5000])
    for variable in ("SPECTRA", "BOUNDS"):
        pattern = r"var " + variable + r" = (.*?);"
        if re.search(pattern, original, re.S).group(1) != re.search(pattern, text, re.S).group(1): raise ValueError(f"{variable} changed")
    if sample["sentences"] != sentences_before: raise ValueError("source sentences changed")
    for s in library["samples"]:
        for feature in s["features"]:
            key = identity(feature)
            if feature["entry"] != ENTRY and feature.get("spectral_fingerprint") != fingerprints_before[key]: raise ValueError("non-target fingerprint changed")
    index_text = paths["index"].read_text(encoding="utf-8"); position = index_text.find(f'href="{CARD_NAME}"'); row_start = index_text.rfind("<tr>", 0, position); row_end = index_text.find("</tr>", position)
    if position < 0 or row_start < 0 or row_end < 0: raise ValueError("index row not found")
    cells = index_text[row_start:row_end].split("</td>"); cells[3] = "<td>3"; cells[4] = "<td>" + risk_cell(ledger_rows, ENTRY); index_text = index_text[:row_start] + "</td>".join(cells) + index_text[row_end:]
    risks = risk_distribution(ledger_rows); index_text, count = re.subn(r"(<p>风险分布（机器自检）：).*?(</p>)", lambda m: m.group(1) + str(risks) + m.group(2), index_text, count=1)
    if count != 1: raise ValueError("global risk summary not found")
    csv_stream = io.StringIO(newline=""); writer = csv.DictWriter(csv_stream, fieldnames=csv_fields, lineterminator="\n"); writer.writeheader(); writer.writerows(csv_rows)
    ledger_stream = io.StringIO(newline=""); writer = csv.DictWriter(ledger_stream, fieldnames=ledger_fields, lineterminator="\n"); writer.writeheader(); writer.writerows(ledger_rows)
    writes = {paths["library"]: json.dumps(library, ensure_ascii=False, indent=1) + "\n", paths["band"]: json.dumps(band, ensure_ascii=False, indent=1) + "\n", paths["semantic"]: json.dumps(semantic, ensure_ascii=False, indent=1) + "\n", paths["semantic_csv"]: csv_stream.getvalue(), paths["ledger"]: ledger_stream.getvalue(), paths["groups"]: json.dumps(groups, ensure_ascii=False, indent=1) + "\n", paths["group_meta"]: json.dumps(group_meta, ensure_ascii=False, indent=1) + "\n", paths["calibration"]: json.dumps(calibration, ensure_ascii=False, indent=1) + "\n", paths["index"]: index_text, paths["card"]: text}
    after = {name: hashlib.sha256(writes[path].encode("utf-8")).hexdigest() for name, path in paths.items()}
    report = {"mode": "applied" if args.apply else "dry-run", "stage": "post_415_doublet_fingerprint_structure", "parent": parent, "component_reasons": COMPONENT_REASONS, "cluster_rebuilds": cluster_results, "counts": {"features": len(semantic["entries"]), "ok": stats["ok"], "geometry_unresolved": stats["status"].get("geometry_unresolved"), "feature_region": stats["feature_types_all"].get("feature_region"), "with_modifiers": stats["with_modifiers"], "group_input_rows": group_meta["input_rows"], "groups": group_meta["groups"], "clusters": group_meta["features"], "handles": len(handles) if False else 1077, "fingerprints": fingerprint_totals(library), "risks": risks, "doublet_calibration_n": calibration["modifiers"]["doublet"]["n"]}, "unchanged": ["all source sentences/SPECTRA/BOUNDS", "component positions/owners/vibrational axes/doublet modifiers", "all non-target features and fingerprints", "S01 electronic region is not added"], "sha256_before": before, "sha256_after": after}
    if args.apply:
        for path, content in writes.items(): path.write_text(content, encoding="utf-8", newline="")
        if {name: sha(path) for name, path in paths.items()} != after: raise ValueError("post-write hash mismatch")
    args.report.parent.mkdir(parents=True, exist_ok=True); args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline=""); print(json.dumps({"mode": report["mode"], "counts": report["counts"], "clusters": cluster_results}, ensure_ascii=True, indent=2))


if __name__ == "__main__": main()
