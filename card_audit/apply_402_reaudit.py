#!/usr/bin/env python3
"""Apply the independently reviewed whole-diagnosis after-state for card 402."""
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
from embed_feature_fingerprints import details_html
from normalize_feature_semantic_tables import CELL_RE, RUNTIME_RE, split_attribution, visible_rows

ENTRY = "WTC_Dust_Debris WTC01-2"
CARD_NAME = "402_WTC_Dust_Debris_WTC01-2.html"
GROUP = "WTC"
GYPSUM = "gypsum"
F004_SEMANTIC = ("triplet features in the 1.42–1.54 microns (slope=0.079, cv=0.012) "
                 "forming the diagnostic stair-step triplet of gypsum [attribution: gypsum]")
F006_SEMANTIC = ("a weak absorption centered at 1.75 microns (depth=0.004, width=0.026 µm) "
                 "matching gypsum band positions and geometry [attribution: gypsum]")
F007_SEMANTIC = ("an absorption centered at 1.94 microns (depth=0.130, width=0.201 µm) "
                 "matching the gypsum 1.95 micron reference band "
                 "[attribution: structural_water|adsorbed_water]")
F009_SEMANTIC = "band feature near 1.975 microns matching gypsum band positions and geometry [attribution: gypsum]"
F010_SEMANTIC = "weak spectral features in the 2 micron region"
F011_SEMANTIC = "band feature near 2.17 microns matching gypsum band positions and geometry [attribution: gypsum]"
F013_SEMANTIC = ("an absorption centered at 2.217 microns (depth=0.002, width=0.035 µm) "
                 "matching gypsum band positions and geometry [attribution: gypsum]")
F014_SEMANTIC = "band feature near 2.268 microns matching gypsum band positions and geometry [attribution: gypsum]"
F009_REASON = "computed band_pos jumps to the adjacent 1.94 micron water band; no resolved local minimum at 1.975 microns"
F010_REASON = "qualitative 2 micron region statement; no discrete band endpoints"
F011_REASON = "handle window 2.1890-2.2240 does not bracket declared center 2.1700; computed band_pos jumps to 2.2100"

AFTER = {
    "F004": {
        "attributions": ["gypsum"], "comparison_targets": [], "shape_notes": ["matches_gypsum"],
        "semantic": F004_SEMANTIC,
    },
    "F006": {
        "attributions": ["gypsum"], "comparison_targets": [], "shape_notes": ["matches_gypsum"],
        "modifiers": ["weak"], "sentence_ids": ["S04", "S08"], "semantic": F006_SEMANTIC,
    },
    "F007": {
        "attributions": ["structural_water", "adsorbed_water"], "attribution_modes": ["and"],
        "comparison_targets": ["gypsum"], "shape_notes": ["matches_gypsum"],
        "sentence_ids": ["S03", "S08"], "semantic": F007_SEMANTIC,
    },
    "F009": {
        "attributions": ["gypsum"], "comparison_targets": [], "shape_notes": ["matches_gypsum"],
        "sentence_ids": ["S02", "S08"], "status": "geometry_unresolved", "reason": F009_REASON,
        "vector": {}, "modifier_scores": {}, "semantic": F009_SEMANTIC,
        "computed_semantic": "band feature near 1.975 microns",
    },
    "F010": {
        "feature_type": "feature_region", "value_kind": "discrete", "role": "position",
        "wavelength": 2.0, "interval": None, "sentence_ids": ["S05"], "modifiers": ["weak"],
        "status": "geometry_unresolved", "reason": F010_REASON, "vector": {}, "modifier_scores": {},
        "semantic": F010_SEMANTIC, "computed_semantic": F010_SEMANTIC,
    },
    "F011": {
        "attributions": ["gypsum"], "comparison_targets": [], "shape_notes": ["matches_gypsum"],
        "status": "geometry_unresolved", "reason": F011_REASON, "vector": {}, "modifier_scores": {},
        "semantic": F011_SEMANTIC, "computed_semantic": "band feature near 2.17 microns",
    },
    "F013": {
        "attributions": ["gypsum"], "comparison_targets": [], "shape_notes": ["matches_gypsum"],
        "semantic": F013_SEMANTIC,
    },
    "F014": {
        "attributions": ["gypsum"], "comparison_targets": [], "shape_notes": ["matches_gypsum"],
        "semantic": F014_SEMANTIC,
    },
}
EXPECTED = {
    "F004": {"attributions": [], "comparison_targets": ["gypsum"], "sentence_ids": ["S07"]},
    "F006": {"attributions": [], "comparison_targets": ["gypsum"], "modifiers": []},
    "F007": {"attributions": ["water"], "comparison_targets": None, "sentence_ids": ["S03"]},
    "F008": {"attributions": [], "comparison_targets": ["gypsum"], "status": "ok", "wavelength": 1.95},
    "F009": {"attributions": [], "comparison_targets": ["gypsum"], "sentence_ids": ["S08"], "status": "ok"},
    "F010": {"feature_type": "band", "status": "ok", "sentence_ids": ["S05"], "modifiers": []},
    "F011": {"attributions": [], "comparison_targets": ["gypsum"], "status": "ok"},
    "F013": {"attributions": [], "comparison_targets": ["gypsum"], "status": "ok"},
    "F014": {"attributions": [], "comparison_targets": ["gypsum"], "status": "geometry_unresolved"},
}
VECTOR_CSV_COLUMNS = ("depth", "width", "ratio", "slope", "abs_slope", "amplitude", "delta",
                      "linear_slope", "monotonic_fraction", "prominence", "flatness", "max_cr_depth",
                      "absence_confirmed", "edge_width", "length")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(feature):
    return feature["entry"], tuple(feature.get("mention_ids", [])), feature["wavelength"], feature["feature_type"]


def semantic_cell(feature, badges):
    narrative, suffix = split_attribution(feature["semantic"])
    if feature.get("attributions") and not suffix:
        raise ValueError(f"missing terminal attribution suffix on {feature['uid']}")
    suffix_html = '<span class="semantic-attribution">' + html.escape(suffix) + " </span>" if suffix else ""
    return ('<td data-field="semantic"><span class="semantic-text" contenteditable="plaintext-only" spellcheck="false">'
            + html.escape(narrative) + "</span>" + suffix_html
            + ("" if suffix or not badges or badges.startswith(" ") else " ")
            + '<span class="semantic-badges">' + badges + "</span></td>")


def computed_cell(feature):
    return ('<td data-field="computed_semantic"><span class="computed-text" contenteditable="plaintext-only" spellcheck="false">'
            + html.escape(feature["computed_semantic"]) + "</span></td>")


def anchor_cell(sentence_ids):
    return '<td data-field="sentence_ids">' + " ".join(
        f'<span class="badge" data-s="{sid}" onclick="event.stopPropagation();hlSent(\'{sid}\')">{sid}</span>'
        for sid in sentence_ids) + "</td>"


def badges_for(feature):
    badges = []
    for modifier in feature.get("modifiers", []):
        badges.append(f'<span class="badge" title="专家修饰词">{html.escape(modifier)}</span>')
    attributions = feature.get("attributions", [])
    if attributions:
        title = "专家矿物/物相归属（析取：或）" if feature.get("attribution_modes") == ["or"] else "专家矿物/物相归属"
        badges.append(f'<span class="badge" style="background:#e0f2e6" title="{title}">→{html.escape("|".join(attributions))}</span>')
    for target in feature.get("comparison_targets", []):
        badges.append(f'<span class="badge" style="background:#e8f0fe" title="比较/参比对象，非本样品归属" data-comparison="{html.escape(target)}">比较:{html.escape(target)}</span>')
    for note in feature.get("shape_notes", []):
        if note == "matches_gypsum":
            badges.append('<span class="badge" title="石膏参考谱带匹配（比较证据）" data-shape="matches_gypsum">匹配石膏</span>')
        else:
            badges.append(f'<span class="badge" data-shape="{html.escape(note)}">{html.escape(note)}</span>')
    return " ".join(badges)


def remove_feature_svg(text, uid):
    patterns = [
        rf'<line id="seg-{uid}"[^>]*/>',
        rf'<circle id="h-{uid}-L"[^>]*/>',
        rf'<circle id="h-{uid}-R"[^>]*/>',
        rf'<text id="lab-{uid}"[^>]*>.*?</text>',
        rf'<div style="font-size:12px" data-fk="{uid}"[^>]*>.*?</div>',
    ]
    for pattern in patterns:
        text, count = re.subn(pattern, "", text, flags=re.S)
        if count != 1:
            raise ValueError(f"expected one card control matching {pattern} for {uid}, got {count}")
    return text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    root = args.root
    card_dir = root / "sample_parse_cards_20261022" / "sample_parse_cards"
    paths = {
        "library": root / "sample_parse_library.json",
        "band": root / "band_kb.json",
        "semantic": root / "semantic_feature_table.json",
        "semantic_csv": root / "semantic_feature_table.csv",
        "ledger": root / "parse_review_ledger.csv",
        "groups": root / "group_rules_v3.json",
        "group_meta": root / "group_rules_v3_meta.json",
        "calibration": root / "modifier_calibration.json",
        "card": card_dir / CARD_NAME,
        "index": card_dir / "index.html",
    }
    before_hashes = {name: sha(path) for name, path in paths.items()}
    library = json.loads(paths["library"].read_text(encoding="utf-8"))
    band = json.loads(paths["band"].read_text(encoding="utf-8"))
    semantic = json.loads(paths["semantic"].read_text(encoding="utf-8"))
    groups = json.loads(paths["groups"].read_text(encoding="utf-8"))
    group_meta = json.loads(paths["group_meta"].read_text(encoding="utf-8"))
    calibration = json.loads(paths["calibration"].read_text(encoding="utf-8"))
    sample = next(s for s in library["samples"] if s["entry"] == ENTRY)
    band_sample = next(s for s in band["expert_samples"] if s["entry"] == ENTRY)
    if len(sample["features"]) != 16 or band_sample["n_features"] != 16:
        raise ValueError("unexpected starting feature count")
    features = {f["uid"]: f for f in sample["features"]}
    semantic_map = {identity(f): f for f in semantic["entries"]}
    band_map = {identity(f): f for f in band["expert_entries"]}
    for uid, expected in EXPECTED.items():
        feature = features[uid]
        for field, value in expected.items():
            if feature.get(field) != value:
                raise ValueError(f"unexpected start state {uid}.{field}: {feature.get(field)!r}")
        for mirror in (semantic_map[identity(feature)], band_map[identity(feature)]):
            for field, value in expected.items():
                if field in {"status", "wavelength"} and mirror is band_map[identity(feature)]:
                    if field == "status":
                        continue
                if field != "semantic" and mirror.get(field) != value:
                    raise ValueError(f"mirror start state {uid}.{field}: {mirror.get(field)!r}")

    before_total = sum(len(s["features"]) for s in library["samples"])
    before_handles = 0
    for path in card_dir.glob("[0-9][0-9][0-9]_*.html"):
        text = path.read_text(encoding="utf-8")
        before_handles += len(json.loads(re.search(r"var HANDLES = (\{.*?\});", text, re.S).group(1)))

    # Delete the unsupported duplicate dust-band row, then apply the reviewed fields.
    sample["features"] = [f for f in sample["features"] if f["uid"] != "F008"]
    deleted_identity = identity(features["F008"])
    semantic["entries"] = [f for f in semantic["entries"] if identity(f) != deleted_identity]
    band["expert_entries"] = [f for f in band["expert_entries"] if identity(f) != deleted_identity]
    band_sample["n_features"] = 15
    for uid, updates in AFTER.items():
        feature = features[uid]
        mirror_key = identity(feature)
        feature.update(updates)
        semantic_map[mirror_key].update(updates)
        band_record = band_map[mirror_key]
        for field, value in updates.items():
            if field in {"semantic", "computed_semantic", "status", "reason", "vector", "modifier_scores", "interval"}:
                continue
            band_record[field] = copy.deepcopy(value)
        if "feature_type" in updates:
            band_record["feature_types"] = [updates["feature_type"]]
        if "role" in updates:
            band_record["roles"] = [updates["role"]]

    original_card = paths["card"].read_text(encoding="utf-8")
    handles = json.loads(re.search(r"var HANDLES = (\{.*?\});", original_card, re.S).group(1))
    for uid in ("F008", "F010"):
        if uid not in handles:
            raise ValueError(f"missing expected handle {uid}")
        del handles[uid]
    for uid in ("F009", "F011"):
        if handles[uid].get("status") != "ok":
            raise ValueError(f"unexpected handle status on {uid}")
        handles[uid]["status"] = "geometry_unresolved"
    features["F010"]["spectral_fingerprint"] = {
        "status": "unavailable", "reason": "missing_endpoints",
        "source_card_sha256": before_hashes["card"], "parts": [],
    }

    # Recompute semantic statistics from actual after-state rows.
    stats = semantic["meta"]["stats"]
    stats["total"] = len(semantic["entries"])
    stats["status"] = dict(collections.Counter(f["status"] for f in semantic["entries"]))
    stats["feature_types_ok"] = dict(collections.Counter(f["feature_type"] for f in semantic["entries"] if f["status"] == "ok"))
    stats["feature_types_all"] = dict(collections.Counter(f["feature_type"] for f in semantic["entries"]))
    stats["ok"] = sum(f["status"] == "ok" for f in semantic["entries"])
    stats["with_modifiers"] = sum(bool(f.get("modifiers")) for f in semantic["entries"])
    stats["negative"] = sum(f.get("polarity") == "absent" for f in semantic["entries"])

    # Semantic CSV: delete F008 and update only the affected columns.
    with paths["semantic_csv"].open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        csv_fields = reader.fieldnames
        csv_rows = list(reader)
    csv_rows = [r for r in csv_rows if not (r["entry"] == ENTRY and r["feature_type"] == "band"
                and abs(float(r["wavelength"]) - 1.95) < 1e-9)]
    semantic_csv_map = {identity(f): f for f in semantic["entries"]}
    for row in csv_rows:
        if row["entry"] != ENTRY:
            continue
        matches = [f for f in sample["features"] if f["entry"] == ENTRY
                   and abs(float(f["wavelength"]) - float(row["wavelength"])) < 1e-9]
        if len(matches) != 1:
            raise ValueError(f"semantic CSV alignment failed for {row['uid'] if 'uid' in row else row['wavelength']}")
        feature = matches[0]
        uid = feature["uid"]
        if uid not in AFTER:
            continue
        for field in ("feature_type", "value_kind", "role", "status", "reason", "semantic"):
            row[field] = str(feature.get(field) or "") if field == "reason" else str(feature[field])
        if uid in {"F009", "F010", "F011"}:
            for column in VECTOR_CSV_COLUMNS:
                row[column] = ""

    # Ledger mirrors and deletion.
    with paths["ledger"].open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        ledger_fields = reader.fieldnames
        ledger_rows = list(reader)
    verdict_note = {(r["entry"], r["uid"]): (r.get("verdict"), r.get("note")) for r in ledger_rows}
    ledger_rows = [r for r in ledger_rows if not (r["entry"] == ENTRY and r["uid"] == "F008")]
    ledger_map = {(r["entry"], r["uid"]): r for r in ledger_rows}
    for uid, updates in AFTER.items():
        row = ledger_map[(ENTRY, uid)]
        for field in ("feature_type", "role", "status", "reason"):
            if field in updates:
                row[field] = updates[field]
        if "sentence_ids" in updates:
            row["sentence_ids"] = ",".join(updates["sentence_ids"])
        if "modifiers" in updates:
            row["expert_modifiers"] = ",".join(updates["modifiers"])
        if "attributions" in updates:
            row["expert_attributions"] = ",".join(updates["attributions"])
        if "semantic" in updates:
            row["expert_semantic"] = updates["semantic"]
        if "computed_semantic" in updates:
            row["computed_semantic"] = updates["computed_semantic"]

    # Rebuild every affected WTC cluster from actual eligible rows, then remove empty clusters.
    cluster_results = []
    for cluster in groups[GROUP]["features"]:
        if ENTRY not in cluster.get("entries", []):
            continue
        before_n = cluster["n"]
        recompute_cluster(GROUP, cluster, semantic["entries"])
        candidates = [f for f in semantic["entries"] if f["entry"] == ENTRY and GROUP in f.get("groups", [])
                      and f["status"] == "ok" and f["feature_type"] == "band" and f.get("polarity") == "present"
                      and abs(f["wavelength"] - cluster["center"]) <= 0.02]
        if not candidates:
            cluster["entries"] = [e for e in cluster["entries"] if e != ENTRY]
            recompute_cluster(GROUP, cluster, semantic["entries"])
        cluster_results.append({"center": cluster["center"], "n_before": before_n, "n_after": cluster["n"],
                                "entry_retained": ENTRY in cluster["entries"]})
    for group_name in list(groups):
        groups[group_name]["features"] = [c for c in groups[group_name]["features"] if c.get("entries")]
    input_rows = [f for f in semantic["entries"] if f["status"] == "ok" and f["feature_type"] == "band" and f.get("polarity") == "present"]
    group_meta["groups"] = len(groups)
    group_meta["features"] = sum(len(g["features"]) for g in groups.values())
    group_meta["input_rows"] = len(input_rows)
    group_meta["spectral_domains"] = dict(collections.Counter(f["spectral_domain"] for f in input_rows))

    # Recompute all band counters and the count-drifted weak calibration.
    entries = band["expert_entries"]
    value_counts = collections.Counter(f["value_kind"] for f in entries)
    for key, value in {
        "expert_entries": len(entries),
        "normal_entries": sum(not f.get("excluded", False) for f in entries),
        "excluded_entries": sum(bool(f.get("excluded", False)) for f in entries),
        "discrete_entries": value_counts["discrete"],
        "range_interval_entries": value_counts["range_interval"],
        "range_upper_bounded_entries": value_counts["range_upper_bounded"],
        "range_lower_bounded_entries": value_counts["range_lower_bounded"],
    }.items():
        band["corpus_stats"][key] = value
    band["corpus_stats"]["feature_types"] = dict(collections.Counter(f["feature_type"] for f in entries))
    band["corpus_stats"]["spectral_domains"] = dict(collections.Counter(f["spectral_domain"] for f in entries))
    band["corpus_stats"]["polarity"] = dict(collections.Counter(f["polarity"] for f in entries))
    for name, item in calibration["modifiers"].items():
        rows = [f for f in semantic["entries"] if f["status"] == "ok" and f["feature_type"] == "band" and name in f.get("modifiers", [])]
        if item["n"] == len(rows):
            continue
        if name != "weak":
            raise ValueError(f"unexpected calibration drift for {name}: {item['n']} -> {len(rows)}")
        item["n"] = len(rows)
        for metric in ("depth", "width", "ratio", "abs_slope"):
            values = [f["vector"][metric] for f in rows if isinstance(f.get("vector"), dict) and isinstance(f["vector"].get(metric), (int, float))]
            q25, median, q75 = (float(x) for x in np.quantile(values, [0.25, 0.5, 0.75]))
            item["metrics"][metric] = {"n": len(values), "q25": q25, "median": median, "q75": q75}

    # Card after-state.
    text = original_card
    before_visible = {r["uid"]: [" ".join(c.split()) for c in r["cells"]] for r in visible_rows(text)}
    expected_visible = {uid: list(cells) for uid, cells in before_visible.items() if uid != "F008"}
    for uid in ("F008", "F010"):
        text = remove_feature_svg(text, uid)
    row008 = re.search(r'<tr data-fk="F008"[^>]*>.*?</tr>', text, re.S)
    if not row008:
        raise ValueError("missing F008 table row")
    text = text[:row008.start()] + text[row008.end():]
    for uid, updates in AFTER.items():
        row_match = re.search(r'<tr data-fk="' + uid + r'"[^>]*>.*?</tr>', text, re.S)
        if not row_match:
            raise ValueError(f"missing card row {uid}")
        row = row_match.group(0)
        cells = list(CELL_RE.finditer(row))
        if len(cells) != 8:
            raise ValueError(f"unexpected cell count for {uid}")
        if "feature_type" in updates:
            row = row[:cells[1].start()] + '<td data-field="feature_type">' + updates["feature_type"] + "</td>" + row[cells[1].end():]
            cells = list(CELL_RE.finditer(row))
            expected_visible[uid][1] = updates["feature_type"]
        if "sentence_ids" in updates:
            row = row[:cells[3].start()] + anchor_cell(updates["sentence_ids"]) + row[cells[3].end():]
            cells = list(CELL_RE.finditer(row))
            expected_visible[uid][3] = " ".join(updates["sentence_ids"])
        row = row[:cells[4].start()] + semantic_cell(features[uid], badges_for(features[uid])) + row[cells[4].end():]
        cells = list(CELL_RE.finditer(row))
        expected_visible[uid][4] = features[uid]["semantic"] + " " + re.sub(r"<[^>]+>", "", badges_for(features[uid]))
        expected_visible[uid][4] = " ".join(expected_visible[uid][4].split())
        if "computed_semantic" in updates:
            row = row[:cells[5].start()] + computed_cell(features[uid]) + row[cells[5].end():]
            cells = list(CELL_RE.finditer(row))
            expected_visible[uid][5] = updates["computed_semantic"]
        if uid in {"F009", "F010", "F011"}:
            geometry = '<td data-field="geometry">—' + details_html(features[uid]) + "</td>"
            row = row[:cells[6].start()] + geometry + row[cells[6].end():]
            cells = list(CELL_RE.finditer(row))
            expected_visible[uid][6] = "—" + " ".join(html.unescape(re.sub(r"<[^>]+>", "", details_html(features[uid]))).split())
            status_html = cells[7].group(1)
            if not re.search(r'\bok\b', status_html):
                raise ValueError(f"expected ok status on {uid}")
            status_html = re.sub(r'\bok\b', "geometry_unresolved", status_html, count=1)
            row = row[:cells[7].start()] + '<td data-field="status_risks">' + status_html + "</td>" + row[cells[7].end():]
            expected_visible[uid][7] = re.sub(r'\bok\b', "geometry_unresolved", expected_visible[uid][7], count=1)
        text = text[:row_match.start()] + row + text[row_match.end():]
    text = re.sub(r"var HANDLES = \{.*?\};", "var HANDLES = " + json.dumps(handles, ensure_ascii=False, separators=(",", ":")) + ";", text, count=1, flags=re.S)
    if "特征 16 条" not in text:
        raise ValueError("card feature-count header not found")
    text = text.replace("特征 16 条", "特征 15 条", 1)
    after_visible = {r["uid"]: [" ".join(c.split()) for c in r["cells"]] for r in visible_rows(text)}
    if after_visible != expected_visible:
        differences = {uid: {"expected": expected_visible.get(uid), "actual": after_visible.get(uid)}
                       for uid in set(expected_visible) | set(after_visible) if expected_visible.get(uid) != after_visible.get(uid)}
        raise ValueError("card visible mismatch: " + json.dumps(differences, ensure_ascii=False)[:6000])
    if len(json.loads(re.search(r"var HANDLES = (\{.*?\});", text, re.S).group(1))) != 10:
        raise ValueError("card handle count after-state is not 10")
    for variable in ("SPECTRA", "BOUNDS"):
        pattern = r"var " + variable + r" = (.*?);"
        if re.search(pattern, original_card, re.S).group(1) != re.search(pattern, text, re.S).group(1):
            raise ValueError(f"runtime {variable} changed")
    if "F008" in {r["uid"] for r in visible_rows(text)}:
        raise ValueError("F008 row survived")
    for uid in ("F001", "F002", "F003", "F004", "F005", "F006", "F007", "F009", "F011", "F012", "F013", "F014", "F015", "F016"):
        before_row = re.search(r'<tr data-fk="' + uid + r'"[^>]*>.*?</tr>', original_card, re.S).group(0)
        after_row = re.search(r'<tr data-fk="' + uid + r'"[^>]*>.*?</tr>', text, re.S).group(0)
        if uid not in {"F009", "F010", "F011"}:
            before_fp = re.search(r'<pre class="fingerprint-json"[^>]*>(.*?)</pre>', before_row, re.S).group(1)
            after_fp = re.search(r'<pre class="fingerprint-json"[^>]*>(.*?)</pre>', after_row, re.S).group(1)
            if before_fp != after_fp:
                raise ValueError(f"unexpected fingerprint change on {uid}")

    index_text = paths["index"].read_text(encoding="utf-8")
    old_index = '<tr><td>402</td><td><a href="402_WTC_Dust_Debris_WTC01-2.html">WTC_Dust_Debris WTC01-2</a></td><td>ArtificialMaterials</td><td>16</td><td>C×3 D×2 E×4</td></tr>'
    new_index = old_index.replace('<td>16</td>', '<td>15</td>', 1)
    if old_index not in index_text:
        raise ValueError("index row 402 not found")
    index_text = index_text.replace(old_index, new_index, 1)

    csv_stream = io.StringIO(newline="")
    writer = csv.DictWriter(csv_stream, fieldnames=csv_fields, lineterminator="\n")
    writer.writeheader(); writer.writerows(csv_rows)
    ledger_stream = io.StringIO(newline="")
    writer = csv.DictWriter(ledger_stream, fieldnames=ledger_fields, lineterminator="\n")
    writer.writeheader(); writer.writerows(ledger_rows)
    if {(r["entry"], r["uid"]): (r.get("verdict"), r.get("note")) for r in ledger_rows} != {k: v for k, v in verdict_note.items() if k != (ENTRY, "F008")}:
        raise ValueError("ledger verdict/note changed")

    writes = {
        paths["library"]: json.dumps(library, ensure_ascii=False, indent=1) + "\n",
        paths["band"]: json.dumps(band, ensure_ascii=False, indent=1) + "\n",
        paths["semantic"]: json.dumps(semantic, ensure_ascii=False, indent=1) + "\n",
        paths["semantic_csv"]: csv_stream.getvalue(),
        paths["ledger"]: ledger_stream.getvalue(),
        paths["groups"]: json.dumps(groups, ensure_ascii=False, indent=1) + "\n",
        paths["group_meta"]: json.dumps(group_meta, ensure_ascii=False, indent=1) + "\n",
        paths["calibration"]: json.dumps(calibration, ensure_ascii=False, indent=1) + "\n",
        paths["card"]: text,
        paths["index"]: index_text,
    }
    after_hashes = {name: hashlib.sha256(writes[path].encode("utf-8")).hexdigest() for name, path in paths.items()}
    report = {
        "mode": "applied" if args.apply else "dry-run",
        "entry": ENTRY,
        "accepted_changes": AFTER,
        "deleted": {"F008": "phantom duplicate of the dust 1.94 micron water band; gypsum 1.95 reference preserved on F007"},
        "counts": {
            "features": [before_total, before_total - 1], "card_features": [16, 15],
            "handles": [before_handles, before_handles - 2], "card_handles": [12, 10],
            "ok": [1175, stats["ok"]], "geometry_unresolved": [177, stats["status"].get("geometry_unresolved")],
            "group_input_rows": [908, group_meta["input_rows"]], "clusters": [577, group_meta["features"]],
            "with_modifiers": [543, stats["with_modifiers"]], "weak_calibration_n": [107, calibration["modifiers"]["weak"]["n"]],
            "risk_counts": "unchanged (F008 had no risk flag)",
        },
        "cluster_rebuilds": cluster_results,
        "unchanged": ["source inventory", "F001/F002/F003/F005/F012/F015/F016", "risk flags", "SPECTRA/BOUNDS", "native/Clark origins", "verdict/note"],
        "sha256_before": before_hashes,
        "sha256_after": after_hashes,
    }
    if args.apply:
        for path, content in writes.items():
            path.write_text(content, encoding="utf-8", newline="")
        actual = {name: sha(path) for name, path in paths.items()}
        if actual != after_hashes:
            raise ValueError("post-write hashes differ from computed after-state")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="")
    print(json.dumps({"mode": report["mode"], "counts": report["counts"], "cluster_rebuilds": cluster_results}, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
