#!/usr/bin/env python3
"""Apply user-reviewed, own-band-validated endpoints for cards 005 and 006."""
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
from apply_B003_reaudit import computed_cell, replace_row, semantic_cell
from apply_B030_reaudit import fingerprint_totals, identity, risk_distribution, sha
from B033_geometry import numeric_values
from build_feature_fingerprints import make_part
from embed_feature_fingerprints import details_html
from normalize_feature_semantic_tables import CELL_RE, visible_rows
from reviewed_band_geometry import compute_reviewed_band_geometry

CARDS = {
    5: ("Chlorite Phyllite CU91-238A", "005_Chlorite_Phyllite_CU91-238A.html"),
    6: ("Chlorite+Muscovite CU93-65A", "006_Chlorite+Muscovite_CU93-65A.html"),
}
ENDPOINTS = {
    5: {"F003": (2.145, 2.235), "F004": (2.235, 2.285), "F005": (2.295, 2.400)},
    6: {"F001": (2.147, 2.230), "F002": (2.234, 2.286), "F003": (2.294, 2.402)},
}
OLD_ENDPOINTS = {
    5: {"F003": (2.145, 2.295), "F004": (2.145, 2.400), "F005": (2.295, 2.400)},
    6: {"F001": (2.147, 2.285), "F002": (2.146, 2.399), "F003": (2.292, 2.492)},
}
AXES = {
    "BECK": "splib07a_Wavelengths_BECK_Beckman_0.2-3.0_microns.txt",
    "ASDNG": "splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt",
}


def replace_depth_width(text, vector):
    text, nd = re.subn(r"depth=[0-9.]+", f"depth={vector['depth']:.3f}", text, count=1)
    text, nw = re.subn(r"width=[0-9.]+", f"width={vector['width']:.3f}", text, count=1)
    if nd != 1 or nw != 1:
        raise ValueError("expected exactly one depth and width in semantic text")
    return text


def set_svg_attr(text, element, attribute, value):
    pattern = r'(<' + element + r'\s+[^>]*\b' + attribute + r'=")[^"]*(")'
    updated, count = re.subn(pattern, lambda m: m.group(1) + value + m.group(2), text, count=1)
    if count != 1:
        raise ValueError(f"expected exactly one SVG attribute: {element} {attribute}")
    return updated


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--usgs", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    root, card_dir = args.root, args.root / "sample_parse_cards_20261022/sample_parse_cards"
    paths = {
        "library": root / "sample_parse_library.json", "band": root / "band_kb.json",
        "semantic": root / "semantic_feature_table.json", "semantic_csv": root / "semantic_feature_table.csv",
        "ledger": root / "parse_review_ledger.csv", "groups": root / "group_rules_v3.json",
        "group_meta": root / "group_rules_v3_meta.json", "calibration": root / "modifier_calibration.json",
        "index_readonly": card_dir / "index.html",
        "inventory_csv_readonly": root / "usgs_415_expert_discussion_samples.csv",
        "inventory_md_readonly": root / "usgs_415_expert_discussion_samples.md",
    }
    for n, (_, name) in CARDS.items():
        paths[f"card{n}"] = card_dir / name
    before = {name: sha(path) for name, path in paths.items()}
    library = json.loads(paths["library"].read_text(encoding="utf-8"))
    band = json.loads(paths["band"].read_text(encoding="utf-8"))
    semantic = json.loads(paths["semantic"].read_text(encoding="utf-8"))
    groups = json.loads(paths["groups"].read_text(encoding="utf-8"))
    group_meta = json.loads(paths["group_meta"].read_text(encoding="utf-8"))
    calibration = json.loads(paths["calibration"].read_text(encoding="utf-8"))
    calibration_before = copy.deepcopy(calibration)
    stats_before = copy.deepcopy(semantic["meta"]["stats"])
    group_meta_before = copy.deepcopy(group_meta)
    samples = {n: next(s for s in library["samples"] if s["entry"] == entry) for n, (entry, _) in CARDS.items()}
    features = {n: {f["uid"]: f for f in samples[n]["features"]} for n in CARDS}
    semantic_map = {identity(f): f for f in semantic["entries"]}
    band_map = {identity(f): f for f in band["expert_entries"]}
    fingerprints_before = {identity(f): copy.deepcopy(f.get("spectral_fingerprint")) for s in library["samples"] for f in s["features"]}
    sentences_before = {n: copy.deepcopy(samples[n]["sentences"]) for n in CARDS}
    old_vectors = {(n, uid): copy.deepcopy(features[n][uid]["vector"]) for n in CARDS for uid in ENDPOINTS[n]}
    old_source_hashes = {(n, uid): features[n][uid]["spectral_fingerprint"]["source_card_sha256"] for n in CARDS for uid in ENDPOINTS[n]}
    card_original = {n: paths[f"card{n}"].read_text(encoding="utf-8") for n in CARDS}
    card_handles = {n: json.loads(re.search(r"var HANDLES = (\{.*?\});", card_original[n], re.S).group(1)) for n in CARDS}
    card_spectra = {n: json.loads(re.search(r"var SPECTRA = (\[.*?\]);", card_original[n], re.S).group(1)) for n in CARDS}
    card_bounds = {n: json.loads(re.search(r"var BOUNDS = (\{.*?\});", card_original[n], re.S).group(1)) for n in CARDS}
    for n in CARDS:
        for uid, (left, right) in OLD_ENDPOINTS[n].items():
            handle = card_handles[n][uid]
            if (handle["L"], handle["R"]) != (left, right) or features[n][uid]["status"] != "ok":
                raise ValueError(f"unexpected start state on {n} {uid}")

    base = args.usgs / "ASCIIdata/ASCIIdata_splib07a"
    vectors, acceptance = {}, {}
    for n in CARDS:
        source = features[n][ENDPOINTS[n].keys().__iter__().__next__()]["source"]
        sensor = source["sensor"]
        x = numeric_values(base / AXES[sensor])
        matches = [p for p in base.rglob(source["record"]) if "errorbars" not in p.parts]
        if len(matches) != 1:
            raise ValueError(f"official record match count on {n}: {len(matches)}")
        y = numeric_values(matches[0])
        if len(x) != len(y):
            raise ValueError(f"official axis/data mismatch on {n}")
        vectors[n], acceptance[n] = compute_reviewed_band_geometry(features[n], ENDPOINTS[n], x, y)

    fingerprint_changes = {}
    for n in CARDS:
        for uid, vector in vectors[n].items():
            feature = features[n][uid]
            key = identity(feature)
            old_fingerprint = copy.deepcopy(feature["spectral_fingerprint"])
            update = {
                "vector": copy.deepcopy(vector),
                "semantic": replace_depth_width(feature["semantic"], vector),
                "computed_semantic": replace_depth_width(feature["computed_semantic"], vector),
            }
            feature.update(copy.deepcopy(update))
            semantic_map[key].update(copy.deepcopy(update))
            band_map[key]["semantic"] = copy.deepcopy(update["semantic"])
            handle = card_handles[n][uid]
            left, right = ENDPOINTS[n][uid]
            handle.update({"L": left, "R": right, "bp": vector["band_pos"], "status": "ok"})
            part, error = make_part(feature, {"handles": card_handles[n], "spectra": card_spectra[n]})
            if error:
                raise ValueError(f"fingerprint failed on {n} {uid}: {error}")
            feature["spectral_fingerprint"] = {"status": "recorded", "reason": None, "source_card_sha256": old_source_hashes[(n, uid)], "parts": [part]}
            semantic_map[key]["spectral_fingerprint"] = copy.deepcopy(feature["spectral_fingerprint"])
            fingerprint_changes[f"{n}:{uid}"] = {
                "points_before": old_fingerprint["parts"][0]["point_count"], "points_after": part["point_count"],
                "left": part["left"], "right": part["right"], "index_start": part["index_start"], "index_end": part["index_end"],
            }

    stats = semantic["meta"]["stats"]
    stats["total"] = len(semantic["entries"])
    stats["status"] = dict(collections.Counter(f["status"] for f in semantic["entries"]))
    stats["feature_types_ok"] = dict(collections.Counter(f["feature_type"] for f in semantic["entries"] if f["status"] == "ok"))
    stats["feature_types_all"] = dict(collections.Counter(f["feature_type"] for f in semantic["entries"]))
    stats["ok"] = sum(f["status"] == "ok" for f in semantic["entries"])
    stats["with_modifiers"] = sum(bool(f.get("modifiers")) for f in semantic["entries"])
    stats["negative"] = sum(f.get("polarity") == "absent" for f in semantic["entries"])
    if stats != stats_before:
        raise ValueError("feature counts or statuses changed unexpectedly")

    with paths["semantic_csv"].open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream); csv_fields = reader.fieldnames; csv_rows = list(reader)
    for n in CARDS:
        entry = CARDS[n][0]
        for uid, vector in vectors[n].items():
            feature = features[n][uid]
            matches = [r for r in csv_rows if r["entry"] == entry and r["feature_type"] == "band" and abs(float(r["wavelength"]) - feature["wavelength"]) < 1e-9]
            if len(matches) != 1:
                raise ValueError(f"semantic CSV match failed on {n} {uid}")
            row = matches[0]
            for column in ("depth", "width", "ratio", "slope", "abs_slope"):
                row[column] = str(vector[column])
            row["semantic"] = feature["semantic"]

    with paths["ledger"].open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream); ledger_fields = reader.fieldnames; ledger_rows = list(reader)
    verdict_note = {(r["entry"], r["uid"]): (r.get("verdict"), r.get("note")) for r in ledger_rows}
    ledger_map = {(r["entry"], r["uid"]): r for r in ledger_rows}
    for n in CARDS:
        for uid in vectors[n]:
            feature = features[n][uid]
            row = ledger_map[(CARDS[n][0], uid)]
            row["expert_semantic"] = feature["semantic"]
            row["computed_semantic"] = feature["computed_semantic"]
    if {(r["entry"], r["uid"]): (r.get("verdict"), r.get("note")) for r in ledger_rows} != verdict_note:
        raise ValueError("ledger verdict/note changed")

    cluster_results = []
    for group_name, data in groups.items():
        for cluster in data["features"]:
            for n in CARDS:
                entry = CARDS[n][0]
                if entry not in cluster.get("entries", []):
                    continue
                for uid in vectors[n]:
                    center = features[n][uid]["wavelength"]
                    if abs(cluster["center"] - center) > 0.02:
                        continue
                    before_n = cluster["n"]
                    recompute_cluster(group_name, cluster, semantic["entries"])
                    if cluster["n"] != before_n or entry not in cluster["entries"]:
                        raise ValueError(f"cluster membership changed on {n} {uid}")
                    cluster_results.append({"group": group_name, "center": cluster["center"], "card": n, "uid": uid, "n": cluster["n"]})
    input_rows = [f for f in semantic["entries"] if f["status"] == "ok" and f["feature_type"] == "band" and f.get("polarity") == "present"]
    group_meta["groups"] = len(groups)
    group_meta["features"] = sum(len(g["features"]) for g in groups.values())
    group_meta["input_rows"] = len(input_rows)
    group_meta["spectral_domains"] = dict(collections.Counter(f["spectral_domain"] for f in input_rows))
    if group_meta != group_meta_before:
        raise ValueError("group/cluster counts changed unexpectedly")
    for name, item in calibration["modifiers"].items():
        rows = [f for f in semantic["entries"] if f["status"] == "ok" and f["feature_type"] == "band" and name in f.get("modifiers", [])]
        item["n"] = len(rows)
        for metric in ("depth", "width", "ratio", "abs_slope"):
            values = [f["vector"][metric] for f in rows if isinstance(f.get("vector"), dict) and isinstance(f["vector"].get(metric), (int, float))]
            q25, median, q75 = (float(x) for x in np.quantile(values, [0.25, 0.5, 0.75]))
            item["metrics"][metric] = {"n": len(values), "q25": q25, "median": median, "q75": q75}
    if calibration != calibration_before:
        raise ValueError("modifier calibration changed although all six target bands have no modifiers")

    card_texts = {}
    for n in CARDS:
        original = card_original[n]
        text = original
        before_visible = {r["uid"]: [" ".join(c.split()) for c in r["cells"]] for r in visible_rows(original)}
        expected = copy.deepcopy(before_visible)
        for uid, vector in vectors[n].items():
            feature = features[n][uid]
            match = re.search(r'<tr data-fk="' + uid + r'"[^>]*>.*?</tr>', text, re.S)
            cells = list(CELL_RE.finditer(match.group(0)))
            badge_match = re.search(r'<span class="semantic-badges">(.*)</span>', cells[4].group(1), re.S)
            badges = badge_match.group(1) if badge_match else ""
            geometry = f"depth={vector['depth']:.3f} width={vector['width']:.3f} ratio={vector['ratio']:.3f}"
            replacements = {4: semantic_cell(feature, badges), 5: computed_cell(feature["computed_semantic"]), 6: geometry + details_html(feature)}
            expected[uid][4] = " ".join((feature["semantic"] + " " + re.sub(r"<[^>]+>", "", badges)).split())
            expected[uid][5] = feature["computed_semantic"]
            expected[uid][6] = geometry + " ".join(html.unescape(re.sub(r"<[^>]+>", "", details_html(feature))).split())
            text = replace_row(text, uid, replacements)
            left, right = ENDPOINTS[n][uid]
            xd = card_bounds[n]["xd"]
            px = lambda w: 46 + (w - xd[0]) / (xd[1] - xd[0]) * 724
            for element, attribute, value in (
                (f'line id="seg-{uid}"', "x1", f"{px(left):.1f}"), (f'line id="seg-{uid}"', "x2", f"{px(right):.1f}"),
                (f'circle id="h-{uid}-L"', "cx", f"{px(left):.1f}"), (f'circle id="h-{uid}-R"', "cx", f"{px(right):.1f}"),
                (f'text id="lab-{uid}"', "x", f"{(px(left) + px(right)) / 2:.1f}"),
            ):
                text = set_svg_attr(text, element, attribute, value)
        text = re.sub(r"var HANDLES = \{.*?\};", "var HANDLES = " + json.dumps(card_handles[n], ensure_ascii=False, separators=(",", ":")) + ";", text, count=1, flags=re.S)
        after_visible = {r["uid"]: [" ".join(c.split()) for c in r["cells"]] for r in visible_rows(text)}
        if after_visible != expected:
            differences = {uid: {"expected": expected.get(uid), "actual": after_visible.get(uid)} for uid in set(expected) | set(after_visible) if expected.get(uid) != after_visible.get(uid)}
            raise ValueError(f"card visible mismatch {n}: " + json.dumps(differences, ensure_ascii=False)[:5000])
        for variable in ("SPECTRA", "BOUNDS"):
            pattern = r"var " + variable + r" = (.*?);"
            if re.search(pattern, original, re.S).group(1) != re.search(pattern, text, re.S).group(1):
                raise ValueError(f"{variable} changed on {n}")
        if re.findall(r"<rect\b[^>]*>", original) != re.findall(r"<rect\b[^>]*>", text):
            raise ValueError(f"region rectangles changed on {n}")
        card_texts[n] = text

    for n in CARDS:
        if samples[n]["sentences"] != sentences_before[n]:
            raise ValueError(f"source sentences changed on {n}")
    target_keys = {identity(features[n][uid]) for n in CARDS for uid in vectors[n]}
    for sample in library["samples"]:
        for feature in sample["features"]:
            key = identity(feature)
            if key not in target_keys and feature.get("spectral_fingerprint") != fingerprints_before[key]:
                raise ValueError(f"non-target fingerprint changed: {key}")
    csv_stream = io.StringIO(newline=""); writer = csv.DictWriter(csv_stream, fieldnames=csv_fields, lineterminator="\n"); writer.writeheader(); writer.writerows(csv_rows)
    ledger_stream = io.StringIO(newline=""); writer = csv.DictWriter(ledger_stream, fieldnames=ledger_fields, lineterminator="\n"); writer.writeheader(); writer.writerows(ledger_rows)
    writes = {
        paths["library"]: json.dumps(library, ensure_ascii=False, indent=1) + "\n",
        paths["band"]: json.dumps(band, ensure_ascii=False, indent=1) + "\n",
        paths["semantic"]: json.dumps(semantic, ensure_ascii=False, indent=1) + "\n",
        paths["semantic_csv"]: csv_stream.getvalue(), paths["ledger"]: ledger_stream.getvalue(),
        paths["groups"]: json.dumps(groups, ensure_ascii=False, indent=1) + "\n",
        paths["group_meta"]: json.dumps(group_meta, ensure_ascii=False, indent=1) + "\n",
        paths["calibration"]: json.dumps(calibration, ensure_ascii=False, indent=1) + "\n",
        **{paths[f"card{n}"]: card_texts[n] for n in CARDS},
    }
    after = {name: hashlib.sha256(writes[path].encode("utf-8")).hexdigest() if path in writes else before[name] for name, path in paths.items()}
    report = {
        "mode": "applied" if args.apply else "dry-run", "stage": "post_415_reviewed_band_endpoint_repair",
        "accepted_endpoints": ENDPOINTS, "acceptance_checks": acceptance,
        "old_vectors": {f"{n}:{uid}": old_vectors[(n, uid)] for n in CARDS for uid in vectors[n]},
        "new_vectors": {f"{n}:{uid}": vectors[n][uid] for n in CARDS for uid in vectors[n]},
        "fingerprint_changes": fingerprint_changes, "cluster_rebuilds": cluster_results,
        "counts": {
            "features": len(semantic["entries"]), "ok": stats["ok"], "geometry_unresolved": stats["status"].get("geometry_unresolved"),
            "group_input_rows": group_meta["input_rows"], "groups": group_meta["groups"], "clusters": group_meta["features"],
            "fingerprints": fingerprint_totals(library), "risks": risk_distribution(ledger_rows),
        },
        "unchanged": [
            "all feature identities/counts/statuses/risks/attributions/origins/modifiers", "all source sentences/SPECTRA/BOUNDS",
            "005 F001/F002 regions and trends", "006 F004 qualitative_region", "all non-target features and fingerprints",
            "cluster membership and modifier calibration", "index and inventory historical fields",
        ],
        "sha256_before": before, "sha256_after": after,
    }
    if args.apply:
        for path, content in writes.items():
            path.write_text(content, encoding="utf-8", newline="")
        if {name: sha(path) for name, path in paths.items()} != after:
            raise ValueError("post-write hash mismatch")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="")
    print(json.dumps({"mode": report["mode"], "counts": report["counts"], "fingerprint_changes": fingerprint_changes, "cluster_rebuilds": len(cluster_results)}, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
