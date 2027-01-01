#!/usr/bin/env python3
"""Apply the independently reviewed B030 semantic and geometry after-states."""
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
from apply_B003_reaudit import computed_cell, replace_row, semantic_cell
from embed_feature_fingerprints import details_html
from normalize_feature_semantic_tables import CELL_RE, visible_rows

CARDS = {
    266: ("Europium_Oxide A-4 SPEX", "266_Europium_Oxide_A-4_SPEX.html"),
    267: ("Europium_Oxide GDS33", "267_Europium_Oxide_GDS33.html"),
    269: ("Fiberglass GDS335 Wh Roofing", "269_Fiberglass_GDS335_Wh_Roofing.html"),
    270: ("Fiberglass GDS336 Grn Roofng", "270_Fiberglass_GDS336_Grn_Roofng.html"),
}
GEOMETRY = {
    (269, "F003"), (269, "F007"), (269, "F009"), (269, "F011"), (269, "F013"),
    (270, "F002"), (270, "F004"), (270, "F008"), (270, "F009"),
    (270, "F010"), (270, "F011"), (270, "F013"),
}
DELETIONS = {(269, "F012"), (270, "F012")}
UPDATES = {
    (266, "F006"): {"modifiers": ["broad"], "semantic": "a broad absorption centered at 2.024 microns (depth=0.438, width=0.244 µm) [attribution: f-f|oh]"},
    (266, "F007"): {"modifiers": ["broad"], "semantic": "a broad absorption centered at 2.182 microns (depth=0.225, width=0.098 µm) [attribution: f-f|oh]"},
    (266, "F008"): {"modifiers": ["broad"], "semantic": "a broad absorption centered at 2.308 microns (depth=0.213, width=0.131 µm) [attribution: f-f|oh]"},
    (266, "F009"): {"modifiers": ["broad"], "semantic": "a broad absorption centered at 2.444 microns (depth=0.134, width=0.085 µm) [attribution: f-f|oh]"},
    (267, "F001"): {
        "modifiers": [], "modifier_scores": {},
        "comparison_targets": ["neodymium", "Europium Oxide A4 SPEX"],
        "semantic": "an absorption near 0.58 microns resembling neodymium spectra and deeper than in Europium Oxide A4 SPEX, possibly indicating trace neodymium contamination [attribution: neodymium]",
    },
    (269, "F003"): {"status": "geometry_unresolved", "reason": "cr_band_pos 1.143 and the window minimum belong to the neighboring 1.1429 band; resolved scalars do not isolate 1.2082", "vector": {}, "modifier_scores": {}, "semantic": "a strong absorption near 1.208 microns", "computed_semantic": "band feature near 1.208 microns"},
    (269, "F007"): {"status": "geometry_unresolved", "reason": "raw/cr minima 1.909/1.907 belong to the neighboring 1.9054 band; resolved scalars do not isolate 1.9482", "vector": {}, "modifier_scores": {}, "semantic": "a strong absorption near 1.948 microns", "computed_semantic": "band feature near 1.948 microns"},
    (269, "F009"): {"status": "geometry_unresolved", "reason": "raw/cr minima 2.144/2.143 belong to the neighboring 2.1429 band; resolved scalars do not isolate 2.1671", "vector": {}, "modifier_scores": {}, "semantic": "a strong absorption near 2.167 microns", "computed_semantic": "band feature near 2.167 microns"},
    (269, "F010"): {"attributions": ["c-h"], "sentence_ids": ["S03", "S04"], "semantic": "a strong absorption near 2.266 microns [attribution: c-h]"},
    (269, "F011"): {"status": "geometry_unresolved", "reason": "cr_band_pos 2.267 belongs to the 2.2662 neighbor and the official window minimum is the right endpoint on a descending continuum", "vector": {}, "modifier_scores": {}, "attributions": ["c-h"], "sentence_ids": ["S03", "S04"], "semantic": "a strong absorption near 2.298 microns [attribution: c-h]", "computed_semantic": "band feature near 2.298 microns"},
    (269, "F013"): {"status": "geometry_unresolved", "reason": "cr_band_pos 2.268 belongs to the 2.2662 neighbor and the official window minimum is an endpoint on a descending continuum", "vector": {}, "modifier_scores": {}, "attributions": ["c-h"], "sentence_ids": ["S03", "S04"], "semantic": "a strong absorption near 2.352 microns [attribution: c-h]", "computed_semantic": "band feature near 2.352 microns"},
    (270, "F002"): {"status": "geometry_unresolved", "reason": "source gives only a local level near 1.0 µm; the unsupported 1.0–2.5 interval is steep and absorption-rich, not a flat region", "vector": {}, "modifier_scores": {}, "semantic": "a locally flat spectrum near 1.0 microns at about 43% reflectance", "computed_semantic": "flat_region feature near 1 microns"},
    (270, "F004"): {"status": "geometry_unresolved", "reason": "cr_band_pos 1.143 and the window minimum belong to the neighboring 1.1429 band; resolved scalars do not isolate 1.2083", "vector": {}, "modifier_scores": {}, "semantic": "a strong absorption near 1.208 microns", "computed_semantic": "band feature near 1.208 microns"},
    (270, "F008"): {"status": "geometry_unresolved", "reason": "raw/cr minima 2.144/2.143 belong to the neighboring 2.1435 band; resolved scalars do not isolate 2.1660", "vector": {}, "modifier_scores": {}, "semantic": "a strong absorption near 2.166 microns", "computed_semantic": "band feature near 2.166 microns"},
    (270, "F009"): {"status": "geometry_unresolved", "reason": "raw band_pos 2.165 belongs to the 2.1660 neighbor and cr_band_pos 2.143 to the 2.1435 neighbor", "vector": {}, "modifier_scores": {}, "semantic": "a strong absorption near 2.188 microns", "computed_semantic": "band feature near 2.188 microns"},
    (270, "F010"): {"status": "geometry_unresolved", "reason": "raw/cr minima 2.298/2.295 belong to the 2.2952 neighbor and the window minimum is the 2.3524 band", "vector": {}, "modifier_scores": {}, "attributions": ["c-h"], "sentence_ids": ["S03", "S04"], "semantic": "a strong absorption near 2.26 microns [attribution: c-h]", "computed_semantic": "band feature near 2.26 microns"},
    (270, "F011"): {"status": "geometry_unresolved", "reason": "although raw/cr positions are on the stated band, the official window minimum is the right endpoint on a descending continuum; no isolated band geometry is resolved", "vector": {}, "modifier_scores": {}, "attributions": ["c-h"], "sentence_ids": ["S03", "S04"], "semantic": "a strong absorption near 2.295 microns [attribution: c-h]", "computed_semantic": "band feature near 2.295 microns"},
    (270, "F013"): {"status": "geometry_unresolved", "reason": "cr_band_pos 2.296 belongs to the 2.2952 neighbor and the official window minimum is an endpoint on a descending continuum", "vector": {}, "modifier_scores": {}, "attributions": ["c-h"], "sentence_ids": ["S03", "S04"], "semantic": "a strong absorption near 2.352 microns [attribution: c-h]", "computed_semantic": "band feature near 2.352 microns"},
}
CSV_VECTOR_COLUMNS = ("depth", "width", "ratio", "slope", "abs_slope", "amplitude", "delta",
                      "linear_slope", "monotonic_fraction", "prominence", "flatness", "max_cr_depth",
                      "absence_confirmed", "edge_width", "length")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(feature):
    return feature["entry"], tuple(feature.get("mention_ids", [])), feature["wavelength"], feature["feature_type"]


def risk_distribution(rows):
    counter = collections.Counter()
    for row in rows:
        counter.update(token for token in row["risks"].split(",") if token)
    return dict(sorted(counter.items()))


def risk_cell(rows, entry):
    counts = collections.Counter()
    for row in rows:
        if row["entry"] == entry:
            counts.update(token for token in row["risks"].split(",") if token)
    return " ".join(f"{token}×{counts[token]}" for token in sorted(counts)) or "—"


def modifier_badge(name):
    return f'<span class="badge" title="专家修饰词">{name}</span>'


def attribution_badge(name):
    return f'<span class="badge" style="background:#e0f2e6" title="专家矿物/物相归属">→{name}</span>'


def comparison_badge(name):
    return f'<span class="badge" style="background:#e8f0fe" title="比较/参比对象，非本样品归属" data-comparison="{html.escape(name)}">比较:{html.escape(name)}</span>'


def fingerprint_totals(library):
    recorded = unavailable = points = 0
    for sample in library["samples"]:
        for feature in sample["features"]:
            fingerprint = feature.get("spectral_fingerprint") or {}
            if fingerprint.get("status") == "recorded":
                recorded += 1
                points += sum(part.get("point_count", len(part.get("points", []))) for part in fingerprint.get("parts", []))
            else:
                unavailable += 1
    return {"recorded": recorded, "unavailable": unavailable, "points": points}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    root = args.root
    card_dir = root / "sample_parse_cards_20261022" / "sample_parse_cards"
    paths = {
        "library": root / "sample_parse_library.json", "band": root / "band_kb.json",
        "semantic": root / "semantic_feature_table.json", "semantic_csv": root / "semantic_feature_table.csv",
        "ledger": root / "parse_review_ledger.csv", "groups": root / "group_rules_v3.json",
        "group_meta": root / "group_rules_v3_meta.json", "calibration": root / "modifier_calibration.json",
        "index": card_dir / "index.html",
    }
    for number, (_, name) in CARDS.items():
        paths[f"card{number}"] = card_dir / name
    before = {name: sha(path) for name, path in paths.items()}
    library = json.loads(paths["library"].read_text(encoding="utf-8"))
    band = json.loads(paths["band"].read_text(encoding="utf-8"))
    semantic = json.loads(paths["semantic"].read_text(encoding="utf-8"))
    groups = json.loads(paths["groups"].read_text(encoding="utf-8"))
    group_meta = json.loads(paths["group_meta"].read_text(encoding="utf-8"))
    calibration = json.loads(paths["calibration"].read_text(encoding="utf-8"))
    samples = {n: next(s for s in library["samples"] if s["entry"] == entry) for n, (entry, _) in CARDS.items()}
    features = {n: {f["uid"]: f for f in samples[n]["features"]} for n in CARDS}
    semantic_map = {identity(f): f for f in semantic["entries"]}
    band_map = {identity(f): f for f in band["expert_entries"]}
    fingerprints_before = {identity(f): copy.deepcopy(f.get("spectral_fingerprint")) for f in semantic["entries"]}
    sentences_before = {n: copy.deepcopy(samples[n]["sentences"]) for n in CARDS}
    counts_before = {"features": len(semantic["entries"]), "ok": semantic["meta"]["stats"]["ok"],
                     "geometry_unresolved": semantic["meta"]["stats"]["status"].get("geometry_unresolved"),
                     "group_input_rows": group_meta["input_rows"], "clusters": group_meta["features"]}

    for number, uid in GEOMETRY:
        if features[number][uid]["status"] != "ok":
            raise ValueError(f"unexpected geometry start state on {number} {uid}")
    for number, uid in DELETIONS:
        feature = features[number][uid]
        if feature["status"] != "ok" or feature["wavelength"] != 2.3 or feature.get("attributions") != ["c-h"]:
            raise ValueError(f"unexpected deletion start state on {number} {uid}")
    if features[267]["F001"].get("modifiers") != ["strong"]:
        raise ValueError("267 F001 no longer has the expected erroneous strong modifier")
    if features[270]["F002"].get("spectral_fingerprint", {}).get("status") != "recorded":
        raise ValueError("270 F002 expected a recorded pre-change fingerprint")

    for (number, uid), original_update in UPDATES.items():
        update = copy.deepcopy(original_update)
        feature = features[number][uid]
        key = identity(feature)
        if (number, uid) == (270, "F002"):
            update["spectral_fingerprint"] = {
                "status": "unavailable", "reason": "missing_endpoints",
                "source_card_sha256": feature["spectral_fingerprint"]["source_card_sha256"], "parts": [],
            }
        feature.update(copy.deepcopy(update))
        semantic_map[key].update(copy.deepcopy(update))
        mirror = band_map[key]
        for field in ("modifiers", "comparison_targets", "sentence_ids", "attributions", "semantic", "computed_semantic"):
            if field in update and (field in mirror or field in {"modifiers", "comparison_targets", "sentence_ids", "attributions"}):
                mirror[field] = copy.deepcopy(update[field])

    deleted_identities = set()
    for number, uid in sorted(DELETIONS):
        deleted = features[number][uid]
        deleted_identities.add(identity(deleted))
        samples[number]["features"] = [f for f in samples[number]["features"] if f["uid"] != uid]
        next(s for s in band["expert_samples"] if s["entry"] == CARDS[number][0])["n_features"] = 12
    semantic["entries"] = [f for f in semantic["entries"] if identity(f) not in deleted_identities]
    band["expert_entries"] = [f for f in band["expert_entries"] if identity(f) not in deleted_identities]

    stats = semantic["meta"]["stats"]
    stats["total"] = len(semantic["entries"])
    stats["status"] = dict(collections.Counter(f["status"] for f in semantic["entries"]))
    stats["feature_types_ok"] = dict(collections.Counter(f["feature_type"] for f in semantic["entries"] if f["status"] == "ok"))
    stats["feature_types_all"] = dict(collections.Counter(f["feature_type"] for f in semantic["entries"]))
    stats["ok"] = sum(f["status"] == "ok" for f in semantic["entries"])
    stats["with_modifiers"] = sum(bool(f.get("modifiers")) for f in semantic["entries"])
    stats["negative"] = sum(f.get("polarity") == "absent" for f in semantic["entries"])
    entries = band["expert_entries"]
    value_counts = collections.Counter(f["value_kind"] for f in entries)
    for key, value in {
        "expert_entries": len(entries), "normal_entries": sum(not f.get("excluded", False) for f in entries),
        "excluded_entries": sum(bool(f.get("excluded", False)) for f in entries),
        "discrete_entries": value_counts["discrete"], "range_interval_entries": value_counts["range_interval"],
        "range_upper_bounded_entries": value_counts["range_upper_bounded"],
        "range_lower_bounded_entries": value_counts["range_lower_bounded"],
    }.items():
        band["corpus_stats"][key] = value
    band["corpus_stats"]["feature_types"] = dict(collections.Counter(f["feature_type"] for f in entries))
    band["corpus_stats"]["spectral_domains"] = dict(collections.Counter(f["spectral_domain"] for f in entries))
    band["corpus_stats"]["polarity"] = dict(collections.Counter(f["polarity"] for f in entries))

    with paths["semantic_csv"].open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream); csv_fields = reader.fieldnames; csv_rows = list(reader)
    for number, uid in DELETIONS:
        entry = CARDS[number][0]
        matches = [r for r in csv_rows if r["entry"] == entry and r["feature_type"] == "band" and abs(float(r["wavelength"]) - 2.3) < 1e-9]
        if len(matches) != 1:
            raise ValueError(f"CSV deletion alignment failed for {number} {uid}")
        csv_rows.remove(matches[0])
    for (number, uid), update in UPDATES.items():
        feature = features[number][uid]
        matches = [r for r in csv_rows if r["entry"] == CARDS[number][0] and r["feature_type"] == feature["feature_type"]
                   and abs(float(r["wavelength"]) - feature["wavelength"]) < 1e-9]
        if len(matches) != 1:
            raise ValueError(f"CSV alignment failed for {number} {uid}")
        row = matches[0]
        for field in ("status", "reason", "semantic"):
            if field in update:
                row[field] = update[field]
        if (number, uid) in GEOMETRY:
            for column in CSV_VECTOR_COLUMNS:
                row[column] = ""

    with paths["ledger"].open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream); ledger_fields = reader.fieldnames; ledger_rows = list(reader)
    verdict_note = {(r["entry"], r["uid"]): (r.get("verdict"), r.get("note")) for r in ledger_rows}
    ledger_rows = [r for r in ledger_rows if (r["entry"], r["uid"]) not in {(CARDS[n][0], uid) for n, uid in DELETIONS}]
    ledger_map = {(r["entry"], r["uid"]): r for r in ledger_rows}
    for (number, uid), update in UPDATES.items():
        row = ledger_map[(CARDS[number][0], uid)]
        for field in ("status", "reason"):
            if field in update:
                row[field] = update[field]
        if "modifiers" in update:
            row["expert_modifiers"] = ",".join(update["modifiers"])
        if "attributions" in update:
            row["expert_attributions"] = ",".join(update["attributions"])
        if "sentence_ids" in update:
            row["sentence_ids"] = ",".join(update["sentence_ids"])
        if "semantic" in update:
            row["expert_semantic"] = update["semantic"]
        if "computed_semantic" in update:
            row["computed_semantic"] = update["computed_semantic"]
        if (number, uid) in GEOMETRY:
            risks = [x for x in row["risks"].split(",") if x]
            if "C" not in risks:
                risks.append("C")
            row["risks"] = ",".join(risks)
    expected_verdicts = {k: v for k, v in verdict_note.items() if k not in {(CARDS[n][0], uid) for n, uid in DELETIONS}}
    if {(r["entry"], r["uid"]): (r.get("verdict"), r.get("note")) for r in ledger_rows} != expected_verdicts:
        raise ValueError("ledger verdict/note changed")

    targets = {}
    for number, uid in set(UPDATES) | DELETIONS:
        targets.setdefault(number, set()).add(features[number][uid]["wavelength"])
    cluster_results = []
    for group_name, data in groups.items():
        for cluster in list(data["features"]):
            for number, centers in targets.items():
                entry = CARDS[number][0]
                if entry not in cluster.get("entries", []) or not any(abs(cluster["center"] - c) <= 0.02 for c in centers):
                    continue
                before_n = cluster["n"]
                recompute_cluster(group_name, cluster, semantic["entries"])
                candidates = [f for f in semantic["entries"] if f["entry"] == entry and group_name in f.get("groups", [])
                              and f["status"] == "ok" and f["feature_type"] == "band" and f.get("polarity") == "present"
                              and abs(f["wavelength"] - cluster["center"]) <= 0.02]
                if not candidates:
                    cluster["entries"] = [e for e in cluster["entries"] if e != entry]
                    recompute_cluster(group_name, cluster, semantic["entries"])
                cluster_results.append({"group": group_name, "center": cluster["center"], "card": number,
                                        "n_before": before_n, "n_after": cluster["n"], "entry_retained": entry in cluster["entries"]})
    for data in groups.values():
        data["features"] = [c for c in data["features"] if c.get("entries")]
    input_rows = [f for f in semantic["entries"] if f["status"] == "ok" and f["feature_type"] == "band" and f.get("polarity") == "present"]
    group_meta["features"] = sum(len(g["features"]) for g in groups.values())
    group_meta["input_rows"] = len(input_rows)
    group_meta["spectral_domains"] = dict(collections.Counter(f["spectral_domain"] for f in input_rows))

    for name, item in calibration["modifiers"].items():
        rows = [f for f in semantic["entries"] if f["status"] == "ok" and f["feature_type"] == "band" and name in f.get("modifiers", [])]
        item["n"] = len(rows)
        for metric in ("depth", "width", "ratio", "abs_slope"):
            values = [f["vector"][metric] for f in rows if isinstance(f.get("vector"), dict) and isinstance(f["vector"].get(metric), (int, float))]
            q25, median, q75 = (float(x) for x in np.quantile(values, [0.25, 0.5, 0.75]))
            item["metrics"][metric] = {"n": len(values), "q25": q25, "median": median, "q75": q75}

    card_texts = {}
    for number in CARDS:
        original = paths[f"card{number}"].read_text(encoding="utf-8")
        text = original
        handles = json.loads(re.search(r"var HANDLES = (\{.*?\});", text, re.S).group(1))
        if (number, "F012") in DELETIONS:
            text = remove_feature_svg(text, "F012")
            row = re.search(r'<tr data-fk="F012"[^>]*>.*?</tr>', text, re.S)
            if not row:
                raise ValueError(f"{number} F012 row not found")
            text = text[:row.start()] + text[row.end():]
            del handles["F012"]
            text, count = re.subn("特征 13 条", "特征 12 条", text, count=1)
            if count != 1:
                raise ValueError(f"feature summary count not found on {number}")
        for n, uid in GEOMETRY:
            if n == number and uid in handles:
                handles[uid]["status"] = "geometry_unresolved"
                handles[uid].pop("bp", None)
        before_visible = {r["uid"]: [" ".join(c.split()) for c in r["cells"]] for r in visible_rows(original)}
        expected = {uid: list(cells) for uid, cells in before_visible.items() if (number, uid) not in DELETIONS}
        for (n, uid), update in UPDATES.items():
            if n != number:
                continue
            feature = features[n][uid]
            match = re.search(r'<tr data-fk="' + uid + r'"[^>]*>.*?</tr>', text, re.S)
            if not match:
                raise ValueError(f"missing row {number} {uid}")
            cells = list(CELL_RE.finditer(match.group(0)))
            badge_match = re.search(r'<span class="semantic-badges">(.*)</span>', cells[4].group(1), re.S)
            badges = badge_match.group(1) if badge_match else ""
            if "modifiers" in update:
                if not update["modifiers"]:
                    badges = re.sub(r'\s*<span\b[^>]*title="专家修饰词"[^>]*>.*?</span>', "", badges, flags=re.S).strip()
                for modifier in update["modifiers"]:
                    badge = modifier_badge(modifier)
                    if badge not in badges:
                        badges = (badge + " " + badges).strip()
            if "attributions" in update:
                for attribution in update["attributions"]:
                    badge = attribution_badge(attribution)
                    if badge not in badges:
                        badges = (badges + " " + badge).strip()
            if "comparison_targets" in update:
                for target in update["comparison_targets"]:
                    badge = comparison_badge(target)
                    if badge not in badges:
                        badges = (badges + " " + badge).strip()
            replacements = {4: semantic_cell(feature, badges)}
            expected[uid][4] = " ".join((feature["semantic"] + " " + re.sub(r"<[^>]+>", "", badges)).split())
            if "sentence_ids" in update:
                replacements[3] = anchor_cell(update["sentence_ids"])
                expected[uid][3] = " ".join(update["sentence_ids"])
            if "computed_semantic" in update:
                replacements[5] = computed_cell(update["computed_semantic"])
                expected[uid][5] = update["computed_semantic"]
            if (n, uid) in GEOMETRY:
                replacements[6] = "—" + details_html(feature)
                old_status = cells[7].group(1)
                status_html = re.sub(r"\bok\b", "geometry_unresolved", old_status, count=1)
                if status_html == old_status:
                    raise ValueError(f"missing ok status on {n} {uid}")
                if " C" not in status_html:
                    status_html += " C"
                replacements[7] = status_html
                expected[uid][6] = "—" + " ".join(html.unescape(re.sub(r"<[^>]+>", "", details_html(feature))).split())
                expected[uid][7] = status_html
            text = replace_row(text, uid, replacements)
        text = re.sub(r"var HANDLES = \{.*?\};", "var HANDLES = " + json.dumps(handles, ensure_ascii=False, separators=(",", ":")) + ";", text, count=1, flags=re.S)
        after_visible = {r["uid"]: [" ".join(c.split()) for c in r["cells"]] for r in visible_rows(text)}
        if after_visible != expected:
            differences = {uid: {"expected": expected.get(uid), "actual": after_visible.get(uid)}
                           for uid in set(expected) | set(after_visible) if expected.get(uid) != after_visible.get(uid)}
            raise ValueError(f"card visible mismatch {number}: " + json.dumps(differences, ensure_ascii=False)[:5000])
        for variable in ("SPECTRA", "BOUNDS"):
            pattern = r"var " + variable + r" = (.*?);"
            if re.search(pattern, original, re.S).group(1) != re.search(pattern, text, re.S).group(1):
                raise ValueError(f"runtime {variable} changed on {number}")
        card_texts[number] = text

    for n in CARDS:
        if samples[n]["sentences"] != sentences_before[n]:
            raise ValueError(f"source sentences changed on {n}")
    for feature in semantic["entries"]:
        key = identity(feature)
        if key in {(270, "F002")}:
            continue
        if key in fingerprints_before and feature.get("spectral_fingerprint") != fingerprints_before[key]:
            # The only permitted fingerprint change is 270 F002; identity keys are tuples, so check explicitly below.
            if not (feature["entry"] == CARDS[270][0] and feature["wavelength"] == 1.0 and feature["feature_type"] == "flat_region"):
                raise ValueError(f"retained fingerprint changed on {feature['entry']} {feature['wavelength']}")

    index_text = paths["index"].read_text(encoding="utf-8")
    for number in CARDS:
        entry, name = CARDS[number]
        position = index_text.find(f'href="{name}"'); row_start = index_text.rfind("<tr>", 0, position); row_end = index_text.find("</tr>", position)
        if position < 0 or row_start < 0 or row_end < 0:
            raise ValueError(f"index row not found for {number}")
        cells = index_text[row_start:row_end].split("</td>")
        if number in (269, 270):
            cells[3] = re.sub(r"\d+", "12", cells[3], count=1)
        cells[4] = "<td>" + risk_cell(ledger_rows, entry)
        index_text = index_text[:row_start] + "</td>".join(cells) + index_text[row_end:]
    risks = risk_distribution(ledger_rows)
    index_text, count = re.subn(r"(<p>风险分布（机器自检）：).*?(</p>)", lambda m: m.group(1) + str(risks) + m.group(2), index_text, count=1)
    if count != 1:
        raise ValueError("global index risk summary not found")

    csv_stream = io.StringIO(newline="")
    writer = csv.DictWriter(csv_stream, fieldnames=csv_fields, lineterminator="\n"); writer.writeheader(); writer.writerows(csv_rows)
    ledger_stream = io.StringIO(newline="")
    writer = csv.DictWriter(ledger_stream, fieldnames=ledger_fields, lineterminator="\n"); writer.writeheader(); writer.writerows(ledger_rows)
    writes = {
        paths["library"]: json.dumps(library, ensure_ascii=False, indent=1) + "\n",
        paths["band"]: json.dumps(band, ensure_ascii=False, indent=1) + "\n",
        paths["semantic"]: json.dumps(semantic, ensure_ascii=False, indent=1) + "\n",
        paths["semantic_csv"]: csv_stream.getvalue(), paths["ledger"]: ledger_stream.getvalue(),
        paths["groups"]: json.dumps(groups, ensure_ascii=False, indent=1) + "\n",
        paths["group_meta"]: json.dumps(group_meta, ensure_ascii=False, indent=1) + "\n",
        paths["calibration"]: json.dumps(calibration, ensure_ascii=False, indent=1) + "\n",
        paths["index"]: index_text,
        **{paths[f"card{n}"]: text for n, text in card_texts.items()},
    }
    after = {name: hashlib.sha256(writes[path].encode("utf-8")).hexdigest() for name, path in paths.items()}
    report = {
        "mode": "applied" if args.apply else "dry-run", "batch": "B030",
        "accepted_changes": {f"{n}:{uid}": update for (n, uid), update in UPDATES.items()},
        "deleted": {f"{n}:F012": "duplicate S04 regional proxy; C-H transferred to actual listed bands" for n, _ in sorted(DELETIONS)},
        "counts_before": counts_before,
        "counts": {"features": len(semantic["entries"]), "ok": stats["ok"], "geometry_unresolved": stats["status"].get("geometry_unresolved"),
                   "ok_band": stats["feature_types_ok"].get("band"), "flat_region_ok": stats["feature_types_ok"].get("flat_region", 0),
                   "with_modifiers": stats["with_modifiers"], "negative": stats["negative"],
                   "group_input_rows": group_meta["input_rows"], "clusters": group_meta["features"],
                   "spectral_domains": group_meta["spectral_domains"],
                   "strong_calibration_n": calibration["modifiers"]["strong"]["n"],
                   "broad_calibration_n": calibration["modifiers"]["broad"]["n"],
                   "fingerprints": fingerprint_totals(library), "risks": risks},
        "cluster_rebuilds": cluster_results,
        "unchanged": ["all source sentences", "all SPECTRA/BOUNDS", "265 and 268", "all retained measured fingerprints except the invalidated 270 F002 flat interval", "ledger verdict/note"],
        "sha256_before": before, "sha256_after": after,
    }
    if args.apply:
        for path, content in writes.items():
            path.write_text(content, encoding="utf-8", newline="")
        if {name: sha(path) for name, path in paths.items()} != after:
            raise ValueError("post-write hash mismatch")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="")
    print(json.dumps({"mode": report["mode"], "counts": report["counts"], "clusters": cluster_results}, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
