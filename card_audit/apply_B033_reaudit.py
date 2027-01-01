#!/usr/bin/env python3
"""Apply main-thread-reviewed B033 record, semantics and geometry after-states."""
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
from apply_B030_reaudit import (CSV_VECTOR_COLUMNS, fingerprint_totals, identity,
                                risk_cell, risk_distribution, sha)
from B033_geometry import band_geometry, numeric_values
from build_feature_fingerprints import make_part
from embed_feature_fingerprints import details_html
from normalize_feature_semantic_tables import CELL_RE, visible_rows

CARDS = {
    292: ("Lawn_Grass GDS91 Shifts", "292_Lawn_Grass_GDS91_Shifts.html"),
    293: ("Lazurite GDS792 RussianPrem", "293_Lazurite_GDS792_RussianPrem.html"),
    295: ("Lead_White GDS796", "295_Lead_White_GDS796.html"),
    296: ("Lead-tin_yellow GDS793", "296_Lead-tin_yellow_GDS793.html"),
    298: ("Magnesite+Hydromagnesite HS47", "298_Magnesite+Hydromagnesite_HS47.html"),
    299: ("Magnetite_skarn BR93-5B", "299_Magnetite_skarn_BR93-5B.html"),
    301: ("Manganese_violet GDS804", "301_Manganese_violet_GDS804.html"),
}
GEOMETRY = {(293, "F004"), (295, "F005"), (295, "F007"), (296, "F006"), (301, "F003"), (301, "F006")}
UPGRADES = {(292, "F001"), (292, "F002"), (292, "F003"), (292, "F004")}
ENDPOINTS292 = {"F001": (0.89399999, 1.0434999), "F002": (1.0935, 1.2585),
                "F003": (1.2685, 1.6684999), "F004": (1.6684999, 2.2150002)}
CENTERS292 = {"F001": 1.0, "F002": 1.2, "F003": 1.5, "F004": 2.0}
SOURCE292 = {"record": "splib07a_LawnGrass_GDS91b_shifted_3nm_BECKa_AREF.txt",
             "meta_html": "LawnGrass_GDS91b_shifted_3nm_BECKa_AREF.html",
             "sensor": "BECK", "measurement": "AREF", "wavelength_range": [0.20509999, 2.9760001]}
UPDATES = {
    (292, "F001"): {},
    (292, "F002"): {},
    (292, "F003"): {},
    (292, "F004"): {},
    (293, "F004"): {"status": "geometry_unresolved", "reason": "the stated 0.882 shoulder lies on a monotonic rise; raw band_pos 0.842 is a flank point and resolved depth is not an own-band minimum", "vector": {}, "modifier_scores": {}, "semantic": "an absorption shoulder near 0.882 microns", "computed_semantic": "band feature near 0.882 microns"},
    (293, "F005"): {"modifiers": ["weak", "doublet"], "semantic": "a weak vibrational doublet centered at 2.23 microns (depth=0.004, width=0.041 µm)"},
    (295, "F005"): {"status": "geometry_unresolved", "reason": "the stated 1.934 shoulder is not independently resolved; cr_band_pos 2.003 belongs to the neighboring 2.009 band", "vector": {}, "modifier_scores": {}, "semantic": "an absorption shoulder near 1.934 microns", "computed_semantic": "band feature near 1.934 microns"},
    (295, "F007"): {"status": "geometry_unresolved", "reason": "the stated 2.264 shoulder is not independently resolved; raw/cr minima 2.304/2.322 belong to the neighboring 2.322 band", "vector": {}, "modifier_scores": {}, "semantic": "an absorption shoulder near 2.264 microns", "computed_semantic": "band feature near 2.264 microns"},
    (296, "F001"): {"shape_notes": ["sigmoid_edge"], "semantic": "a strong absorption centered at 0.48 microns (depth=0.641, width=0.209 µm) within a strong sigmoidally shaped electronic absorption edge"},
    (296, "F002"): {"shape_notes": ["upper_part_of_sigmoid_edge"], "semantic": "an absorption near 0.532 microns forming the upper part of the sigmoid"},
    (296, "F003"): {"diagnostic_cautions": ["uncertain_origin"], "semantic": "an absorption near 1.445 microns, possibly vibrational"},
    (296, "F004"): {"diagnostic_cautions": ["uncertain_origin"], "semantic": "a broad absorption centered at 1.752 microns (depth=0.010, width=0.172 µm), possibly electronic"},
    (296, "F005"): {"diagnostic_cautions": ["uncertain_origin"], "semantic": "an absorption centered at 2.001 microns (depth=0.002, width=0.028 µm), possibly vibrational"},
    (296, "F006"): {"status": "geometry_unresolved", "reason": "resolved depth is negative and raw/cr positions fall on the neighboring 2.320 structure rather than independently resolving 2.241", "vector": {}, "modifier_scores": {}, "semantic": "a weaker absorption near 2.241 microns", "computed_semantic": "band feature near 2.241 microns"},
    (298, "F001"): {"attributions": ["structural_water", "hydromagnesite"], "attribution_modes": ["and"], "exclusions": ["smectite"], "modifiers": ["broad", "intense"], "sentence_ids": ["S01", "S02"], "semantic": "a broad intense absorption centered at 1.54 microns (depth=0.002, width=0.057 µm), suggesting hydrogen bonded structural water most likely as a component of hydromagnesite; smectite is unlikely to account for the long-wavelength position [attribution: structural_water|hydromagnesite]"},
    (298, "F002"): {"attributions": ["structural_water", "hydromagnesite"], "attribution_modes": ["and"], "exclusions": ["smectite"], "modifiers": ["broad", "intense"], "sentence_ids": ["S01", "S02"], "semantic": "a broad intense absorption centered at 2 microns (depth=0.048, width=0.264 µm), suggesting hydrogen bonded structural water most likely as a component of hydromagnesite; smectite is unlikely to account for the long-wavelength position [attribution: structural_water|hydromagnesite]"},
    (299, "F001"): {"semantic": "a moderate Fe2+ absorption near 1 microns (depth=0.097, width=0.297 µm) [attribution: fe+2]"},
    (301, "F001"): {"wavelength": 0.433, "role": "position", "modifiers": ["strong"], "shape_notes": ["shoulder at 0.444"], "semantic": "a strong reflectance peak near 0.433 microns (prominence=0.120) with a weak shoulder at 0.444 microns", "computed_semantic": "a reflectance peak near 0.433 microns (prominence=0.120)"},
    (301, "F003"): {"feature_type": "peak", "status": "geometry_unresolved", "reason": "official maximum confirms a peak, but the right half-height flank is unresolved; the old negative-depth band interval excludes the stated peak and is invalid", "vector": {}, "modifier_scores": {}, "semantic": "a strong reflectance peak near 0.694 microns", "computed_semantic": "peak feature near 0.694 microns"},
    (301, "F004"): {"shape_notes": ["asymmetric"], "semantic": "a broad asymmetric absorption centered at 0.948 microns (depth=0.150, width=0.294 µm)"},
    (301, "F006"): {"status": "geometry_unresolved", "reason": "cr_band_pos 2.150 belongs to the neighboring 2.156 band; the shared-window continuum-removed depth does not independently resolve 2.043 despite its own raw minimum at 2.052", "vector": {}, "modifier_scores": {}, "semantic": "an absorption near 2.043 microns", "computed_semantic": "band feature near 2.043 microns"},
}
SHAPE_LABELS = {"sigmoid_edge": "sigmoid边阶", "upper_part_of_sigmoid_edge": "sigmoid上段",
                "asymmetric": "不对称", "shoulder at 0.444": "弱肩@0.444"}


def score(value):
    return {"score": min(1.0, value / 0.5), "evidence": {"depth": value, "rule": "depth≥0.20/0.25"}}


def modifier_badge(name):
    return f'<span class="badge" title="专家修饰词">{html.escape(name)}</span>'


def attribution_badge(name, disjunctive=False):
    title = "专家矿物/物相归属（析取：或）" if disjunctive else "专家矿物/物相归属"
    return f'<span class="badge" style="background:#e0f2e6" title="{title}">→{html.escape(name)}</span>'


def exclusion_badge(name):
    return f'<span class="badge" style="background:#fbe4e4" title="负诊断排除">排除:{html.escape(name)}</span>'


def band_geometry_cell(feature):
    vector = feature["vector"]
    return f"depth={vector['depth']:.4f} width={vector['width']:.3f} ratio={vector['ratio']:.3f}" + details_html(feature)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--usgs", type=Path, required=True)
    parser.add_argument("--verification", type=Path, required=True)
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
    verification = json.loads(args.verification.read_text(encoding="utf-8"))
    samples = {n: next(s for s in library["samples"] if s["entry"] == entry) for n, (entry, _) in CARDS.items()}
    features = {n: {f["uid"]: f for f in samples[n]["features"]} for n in CARDS}
    semantic_map = {identity(f): f for f in semantic["entries"]}
    band_map = {identity(f): f for f in band["expert_entries"]}
    fingerprints_before = {identity(f): copy.deepcopy(f.get("spectral_fingerprint")) for f in semantic["entries"]}
    sentences_before = {n: copy.deepcopy(samples[n]["sentences"]) for n in CARDS}
    old_states = {(n, uid): {"wavelength": features[n][uid]["wavelength"], "feature_type": features[n][uid]["feature_type"]} for n, uid in UPDATES}
    f001_fingerprint_before = copy.deepcopy(features[301]["F001"]["spectral_fingerprint"])
    card_original = {}
    card_handles = {}
    card_spectra = {}
    for number, (_, name) in CARDS.items():
        text = paths[f"card{number}"].read_text(encoding="utf-8")
        card_original[number] = text
        card_handles[number] = json.loads(re.search(r"var HANDLES = (\{.*?\});", text, re.S).group(1))
        card_spectra[number] = json.loads(re.search(r"var SPECTRA = (.*?);", text, re.S).group(1))
    counts_before = {"features": len(semantic["entries"]), "ok": semantic["meta"]["stats"]["ok"],
                     "geometry_unresolved": semantic["meta"]["stats"]["status"].get("geometry_unresolved"),
                     "group_input_rows": group_meta["input_rows"], "clusters": group_meta["features"]}

    for number, uid in GEOMETRY:
        if features[number][uid]["status"] != "ok":
            raise ValueError(f"unexpected geometry start state on {number} {uid}")
    for number, uid in UPGRADES:
        if features[number][uid]["status"] != "geometry_unresolved" or card_handles[number][uid]["curve"] != 0:
            raise ValueError(f"unexpected 292 upgrade start state on {uid}")
    if features[301]["F001"]["wavelength"] != 0.444 or features[301]["F001"].get("modifiers") != ["weak"]:
        raise ValueError("301 F001 unexpected start state")
    if features[301]["F003"]["feature_type"] != "band" or features[301]["F003"]["vector"].get("depth") >= 0:
        raise ValueError("301 F003 expected negative-depth band")
    for uid in ("F001", "F002"):
        if features[298][uid].get("attributions") != ["water"]:
            raise ValueError(f"298 {uid} expected water before full attribution restoration")
    aux292 = next(a for a in samples[292]["auxiliary"] if a.get("mention_ids") == ["M009"])
    aux292_band = next(a for a in band["auxiliary_mentions"] if a["entry"] == CARDS[292][0] and a.get("mention_ids") == ["M009"])
    if aux292["feature_type"] != "edge" or aux292_band["feature_type"] != "edge":
        raise ValueError("M009 expected edge on both auxiliary mirrors")

    # Compute and independently verify the exact 292 replacement geometry before updating any mirror.
    base = args.usgs / "ASCIIdata" / "ASCIIdata_splib07a"
    x292 = numeric_values(base / "splib07a_Wavelengths_BECK_Beckman_0.2-3.0_microns.txt")
    y292 = numeric_values(base / "ChapterV_Vegetation" / SOURCE292["record"])
    if len(x292) != len(y292):
        raise ValueError("292 official axis/data mismatch")
    vectors292 = {}
    for uid, center in CENTERS292.items():
        left, right = ENDPOINTS292[uid]
        vector = band_geometry(x292, y292, center, left, right)
        if vector != verification["proposed_geometry"][f"292_{uid}"]:
            raise ValueError(f"292 {uid} geometry differs from independent verification")
        vectors292[uid] = vector
    if verification["proposed_geometry"]["301_F003_peak"].get("status") != "geometry_unresolved":
        raise ValueError("301 F003 independent verification no longer supports unresolved peak")

    effective_updates = copy.deepcopy(UPDATES)
    for (number, uid), original_update in UPDATES.items():
        update = copy.deepcopy(original_update)
        feature = features[number][uid]
        key = identity(feature)
        if (number, uid) in UPGRADES:
            vector = vectors292[uid]
            center = CENTERS292[uid]
            depth_text, width_text = f"{vector['depth']:.3f}", f"{vector['width']:.3f}"
            update.update({
                "source": copy.deepcopy(SOURCE292), "status": "ok", "reason": "", "attributions": ["liquid_water"],
                "vector": vector, "modifier_scores": {"strong": score(vector["depth"])},
                "semantic": f"a strong absorption centered at {center:g} microns (depth={depth_text}, width={width_text} µm) [attribution: liquid_water]",
                "computed_semantic": f"an absorption centered at {center:g} microns (depth={depth_text}, width={width_text} µm)",
            })
            handle = card_handles[number][uid]
            handle.update({"curve": 4, "L": vector["full_left"], "R": vector["full_right"], "bp": vector["band_pos"], "status": "ok", "draggable": True})
        if (number, uid) == (293, "F005"):
            update["modifier_scores"] = {**(feature.get("modifier_scores") or {}), "doublet": {"score": None, "evidence": {"rule": "需多带联合判定，当前仅保留标签"}}}
        if number == 298:
            update["modifier_scores"] = {**(feature.get("modifier_scores") or {}), "intense": score(feature["vector"]["depth"])}
        if (number, uid) == (301, "F001"):
            update["modifier_scores"] = {"strong": score(feature["vector"]["prominence"])}
        if (number, uid) == (301, "F003"):
            update["spectral_fingerprint"] = {"status": "unavailable", "reason": "missing_endpoints",
                                              "source_card_sha256": feature["spectral_fingerprint"]["source_card_sha256"], "parts": []}
            card_handles[number].pop(uid, None)
        effective_updates[(number, uid)] = copy.deepcopy(update)
        feature.update(copy.deepcopy(update))
        semantic_map[key].update(copy.deepcopy(update))
        if (number, uid) in UPGRADES:
            card = {"handles": card_handles[number], "spectra": card_spectra[number]}
            part, error = make_part(feature, card)
            if error:
                raise ValueError(f"292 {uid} fingerprint error: {error}")
            feature["spectral_fingerprint"] = {"status": "recorded", "reason": None,
                                               "source_card_sha256": feature["spectral_fingerprint"]["source_card_sha256"], "parts": [part]}
            semantic_map[key]["spectral_fingerprint"] = copy.deepcopy(feature["spectral_fingerprint"])
        mirror = band_map[key]
        for field in ("wavelength", "feature_type", "role", "attributions", "attribution_modes", "exclusions", "modifiers", "shape_notes", "sentence_ids", "semantic", "computed_semantic", "source"):
            if field in update and (field in mirror or field not in {"semantic", "computed_semantic", "source"}):
                mirror[field] = copy.deepcopy(update[field])
        if "feature_type" in update:
            mirror["feature_types"] = [update["feature_type"]]

    # Auxiliary ratio-hump type only; shift method context is intentionally retained.
    for auxiliary in (aux292, aux292_band):
        auxiliary["feature_type"] = "peak"
        auxiliary["feature_types"] = ["peak"]

    stats = semantic["meta"]["stats"]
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
        "range_upper_bounded_entries": value_counts["range_upper_bounded"], "range_lower_bounded_entries": value_counts["range_lower_bounded"],
    }.items():
        band["corpus_stats"][key] = value
    band["corpus_stats"]["feature_types"] = dict(collections.Counter(f["feature_type"] for f in entries))
    band["corpus_stats"]["spectral_domains"] = dict(collections.Counter(f["spectral_domain"] for f in entries))
    band["corpus_stats"]["polarity"] = dict(collections.Counter(f["polarity"] for f in entries))

    with paths["semantic_csv"].open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream); csv_fields = reader.fieldnames; csv_rows = list(reader)
    for (number, uid), update in effective_updates.items():
        feature = features[number][uid]
        old = old_states[(number, uid)]
        matches = [r for r in csv_rows if r["entry"] == CARDS[number][0] and r["feature_type"] == old["feature_type"] and abs(float(r["wavelength"]) - old["wavelength"]) < 1e-9]
        if len(matches) != 1:
            raise ValueError(f"CSV alignment failed for {number} {uid}")
        row = matches[0]
        for field in ("wavelength", "feature_type", "role", "status", "reason", "semantic"):
            if field in update:
                row[field] = str(update[field])
        if (number, uid) in UPGRADES:
            row["record"] = SOURCE292["record"]; row["sensor"] = "BECK"; row["measurement"] = "AREF"
            for column in CSV_VECTOR_COLUMNS:
                row[column] = ""
            for column in ("depth", "width", "ratio", "slope", "abs_slope"):
                row[column] = str(feature["vector"][column])
        elif (number, uid) in GEOMETRY:
            for column in CSV_VECTOR_COLUMNS:
                row[column] = ""

    with paths["ledger"].open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream); ledger_fields = reader.fieldnames; ledger_rows = list(reader)
    verdict_note = {(r["entry"], r["uid"]): (r.get("verdict"), r.get("note")) for r in ledger_rows}
    ledger_map = {(r["entry"], r["uid"]): r for r in ledger_rows}
    for (number, uid), original_update in UPDATES.items():
        feature = features[number][uid]
        update = {**original_update}
        if (number, uid) in UPGRADES:
            update = {**update, "status": "ok", "reason": "", "attributions": ["liquid_water"], "semantic": feature["semantic"], "computed_semantic": feature["computed_semantic"]}
        row = ledger_map[(CARDS[number][0], uid)]
        for field in ("wavelength", "feature_type", "role", "status", "reason"):
            if field in update:
                row[field] = str(update[field])
        if "attributions" in update:
            row["expert_attributions"] = ",".join(update["attributions"])
        if "modifiers" in update:
            row["expert_modifiers"] = ",".join(update["modifiers"])
        if "sentence_ids" in update:
            row["sentence_ids"] = ",".join(update["sentence_ids"])
        if "semantic" in update:
            row["expert_semantic"] = update["semantic"]
        if "computed_semantic" in update:
            row["computed_semantic"] = update["computed_semantic"]
        risks = [x for x in row["risks"].split(",") if x]
        if (number, uid) in GEOMETRY and "C" not in risks:
            risks.append("C")
        if (number, uid) in UPGRADES:
            risks = [x for x in risks if x != "C"]
        row["risks"] = ",".join(risks)
    if {(r["entry"], r["uid"]): (r.get("verdict"), r.get("note")) for r in ledger_rows} != verdict_note:
        raise ValueError("ledger verdict/note changed")

    targets = {}
    for number, uid in effective_updates:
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
    # The four upgraded Lawn rows create a new group and four clusters from live rows.
    lawn_quote = next(s["quote"] for s in band["expert_samples"] if s["entry"] == CARDS[292][0])
    groups.setdefault("Lawn", {"features": []})
    for uid, center in CENTERS292.items():
        cluster = {"center": center, "entries": [CARDS[292][0]], "quote": lawn_quote}
        recompute_cluster("Lawn", cluster, semantic["entries"])
        if cluster["n"] != 1:
            raise ValueError(f"new Lawn cluster {center} did not rebuild from live row")
        groups["Lawn"]["features"].append(cluster)
        cluster_results.append({"group": "Lawn", "center": center, "card": 292, "n_before": 0, "n_after": 1, "entry_retained": True})
    input_rows = [f for f in semantic["entries"] if f["status"] == "ok" and f["feature_type"] == "band" and f.get("polarity") == "present"]
    group_meta["groups"] = len(groups)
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
        original = card_original[number]
        text = original
        handles = card_handles[number]
        if number == 301:
            text = remove_feature_svg(text, "F003")
        for n, uid in GEOMETRY:
            if n == number and uid in handles:
                handles[uid]["status"] = "geometry_unresolved"
                handles[uid].pop("bp", None)
        before_visible = {r["uid"]: [" ".join(c.split()) for c in r["cells"]] for r in visible_rows(original)}
        expected = copy.deepcopy(before_visible)
        for (n, uid), original_update in effective_updates.items():
            if n != number:
                continue
            feature = features[n][uid]
            update = original_update
            match = re.search(r'<tr data-fk="' + uid + r'"[^>]*>.*?</tr>', text, re.S)
            if not match:
                raise ValueError(f"missing row {number} {uid}")
            cells = list(CELL_RE.finditer(match.group(0)))
            badge_match = re.search(r'<span class="semantic-badges">(.*)</span>', cells[4].group(1), re.S)
            badges = badge_match.group(1) if badge_match else ""
            if "attributions" in update:
                badges = re.sub(r'\s*<span\b[^>]*title="专家矿物/物相归属(?:（析取：或）)?"[^>]*>.*?</span>', "", badges, flags=re.S).strip()
                for attribution in update["attributions"]:
                    badges = (badges + " " + attribution_badge(attribution, feature.get("attribution_modes") == ["or"])).strip()
            if "modifiers" in update:
                badges = re.sub(r'\s*<span\b[^>]*title="专家修饰词"[^>]*>.*?</span>', "", badges, flags=re.S).strip()
                for modifier in update["modifiers"]:
                    badges = (modifier_badge(modifier) + " " + badges).strip()
            if "exclusions" in update:
                for exclusion in update["exclusions"]:
                    badge = exclusion_badge(exclusion)
                    if badge not in badges:
                        badges = (badges + " " + badge).strip()
            if "shape_notes" in update:
                for note in update["shape_notes"]:
                    badge = f'<span class="badge" style="background:#fdf6e3" title="形态/判定限制" data-shape="{html.escape(note)}">{html.escape(SHAPE_LABELS[note])}</span>'
                    if badge not in badges:
                        badges = (badges + " " + badge).strip()
            if "diagnostic_cautions" in update:
                for caution in update["diagnostic_cautions"]:
                    if caution == "uncertain_origin":
                        badge = '<span class="badge" style="background:#fff3cd" title="来源为 electronic?/vibrational? 的或然成因表述" data-caution="uncertain_origin">成因不确定</span>'
                    else:
                        badge = f'<span class="badge" data-caution="{html.escape(caution)}">{html.escape(caution)}</span>'
                    if badge not in badges:
                        badges = (badges + " " + badge).strip()
            replacements = {4: semantic_cell(feature, badges)}
            expected[uid][4] = " ".join((feature["semantic"] + " " + re.sub(r"<[^>]+>", "", badges)).split())
            if "wavelength" in update:
                replacements[0] = f"{update['wavelength']:g}"
                expected[uid][0] = f"{update['wavelength']:g}"
            if "feature_type" in update:
                replacements[1] = update["feature_type"]
                expected[uid][1] = update["feature_type"]
            if "role" in update:
                replacements[2] = update["role"]
                expected[uid][2] = update["role"]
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
            if (n, uid) in UPGRADES:
                replacements[6] = band_geometry_cell(feature)
                status_html = re.sub(r"\bgeometry_unresolved\b", "ok", cells[7].group(1), count=1)
                status_html = " ".join(token for token in status_html.split() if token != "C")
                replacements[7] = status_html
                expected[uid][6] = " ".join(html.unescape(re.sub(r"<[^>]+>", "", band_geometry_cell(feature))).split())
                expected[uid][7] = status_html
            text = replace_row(text, uid, replacements)
        text = re.sub(r"var HANDLES = \{.*?\};", "var HANDLES = " + json.dumps(handles, ensure_ascii=False, separators=(",", ":")) + ";", text, count=1, flags=re.S)
        after_visible = {r["uid"]: [" ".join(c.split()) for c in r["cells"]] for r in visible_rows(text)}
        if after_visible != expected:
            differences = {uid: {"expected": expected.get(uid), "actual": after_visible.get(uid)} for uid in set(expected) | set(after_visible) if expected.get(uid) != after_visible.get(uid)}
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
        if key in fingerprints_before and feature.get("spectral_fingerprint") != fingerprints_before[key]:
            if feature["entry"] != CARDS[292][0]:
                raise ValueError(f"retained fingerprint changed on {feature['entry']} {feature['wavelength']}")
    f001_new = features[301]["F001"]
    if f001_new["spectral_fingerprint"] != f001_fingerprint_before:
        raise ValueError("301 F001 peak fingerprint changed while correcting position")

    index_text = paths["index"].read_text(encoding="utf-8")
    for number in CARDS:
        entry, name = CARDS[number]
        position = index_text.find(f'href="{name}"'); row_start = index_text.rfind("<tr>", 0, position); row_end = index_text.find("</tr>", position)
        if position < 0 or row_start < 0 or row_end < 0:
            raise ValueError(f"index row not found for {number}")
        cells = index_text[row_start:row_end].split("</td>")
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
        paths["index"]: index_text, **{paths[f"card{n}"]: text for n, text in card_texts.items()},
    }
    after = {name: hashlib.sha256(writes[path].encode("utf-8")).hexdigest() for name, path in paths.items()}
    report = {
        "mode": "applied" if args.apply else "dry-run", "batch": "B033",
        "accepted_changes": {f"{n}:{uid}": update for (n, uid), update in effective_updates.items()},
        "auxiliary_changes": {"292:M009": {"feature_type": "peak", "shift_notes": ["shift"]}},
        "geometry_292": vectors292,
        "counts_before": counts_before,
        "counts": {"features": len(semantic["entries"]), "ok": stats["ok"], "geometry_unresolved": stats["status"].get("geometry_unresolved"),
                   "ok_band": stats["feature_types_ok"].get("band"), "ok_peak": stats["feature_types_ok"].get("peak"), "peak_all": stats["feature_types_all"].get("peak"),
                   "with_modifiers": stats["with_modifiers"], "negative": stats["negative"], "groups": group_meta["groups"], "group_input_rows": group_meta["input_rows"], "clusters": group_meta["features"],
                   "spectral_domains": group_meta["spectral_domains"], "strong_calibration_n": calibration["modifiers"]["strong"]["n"], "intense_calibration_n": calibration["modifiers"]["intense"]["n"],
                   "doublet_calibration_n": calibration["modifiers"].get("doublet", {}).get("n"), "fingerprints": fingerprint_totals(library), "risks": risks},
        "cluster_rebuilds": cluster_results,
        "unchanged": ["all source sentences", "all SPECTRA/BOUNDS", "294/297/300", "all retained measured fingerprints except 292 re-sourcing and invalid 301 F003 band interval", "ledger verdict/note"],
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
