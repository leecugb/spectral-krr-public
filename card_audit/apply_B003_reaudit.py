#!/usr/bin/env python3
"""Apply the independently reviewed B003 semantic and geometry after-states."""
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
from apply_dual_origin_axes import origin_badge
from build_feature_fingerprints import make_part
from embed_feature_fingerprints import details_html
from normalize_feature_semantic_tables import CELL_RE, RUNTIME_RE, split_attribution, visible_rows

ROOT_USGS = Path(r"D:\usgs_splib07")
ENTRIES = {
    14: "MedHi Al-muscovite +others CU91-252D",
    15: "Medlow Al-muscovite CU91-250A",
    16: "Montmorillonite-Na + others CU93-52A",
    22: "Muscovite+Chlorite CU91-253D",
}
CARDS = {
    14: "014_MedHi_Al-muscovite_+others_CU91-252D.html",
    15: "015_Medlow_Al-muscovite_CU91-250A.html",
    16: "016_Montmorillonite-Na_+_others_CU93-52A.html",
    22: "022_Muscovite+Chlorite_CU91-253D.html",
}
ORIGINS = {
    (14, "F002"): (["1st OH overtone"], ["overtone"]),
    (14, "F003"): (["Al-OH combination"], ["combination"]),
    (15, "F003"): (["1st OH overtone"], ["overtone"]),
    (15, "F004"): (["Al-OH combination"], ["combination"]),
    (16, "F002"): (["1st OH overtone"], ["overtone"]),
    (22, "F003"): (["Al-OH combination"], ["combination"]),
}
F004_SEMANTIC = "a weak absorption near 2.257 microns, possibly indicating jarosite under the goethite coating [attribution: jarosite]"
F004_COMPUTED = "band feature near 2.257 microns"
F004_REASON = "no resolvable local minimum at 2.257 microns; band_pos and continuum removal capture the neighboring 2.2 micron band"
SOURCE022 = {
    "record": "splib07a_Muscovite+Chlorite_CU91-253D_NIC4a_RREF.txt",
    "meta_html": "Muscovite+Chlorite_CU91-253D_NIC4a_RREF.html",
    "sensor": "NIC4", "measurement": "RREF",
    "wavelength_range": [1.3682116, 5.3061967],
}
VECTOR_CSV_COLUMNS = ("depth", "width", "ratio", "slope", "abs_slope", "amplitude", "delta",
                      "linear_slope", "monotonic_fraction", "prominence", "flatness", "max_cr_depth",
                      "absence_confirmed", "edge_width", "length")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(feature):
    return feature["entry"], tuple(feature.get("mention_ids", [])), feature["wavelength"], feature["feature_type"]


def numeric_values(path):
    values = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            values.append(float(line.strip()))
        except ValueError:
            pass
    return np.array(values, dtype=float)


def trend_vector():
    record = ROOT_USGS / "ASCIIdata" / "ASCIIdata_splib07a" / "ChapterS_SoilsAndMixtures" / SOURCE022["record"]
    wavelengths = ROOT_USGS / "ASCIIdata" / "ASCIIdata_splib07a" / "splib07a_Wavelengths_NIC4_Nicolet_1.12-216microns.txt"
    x, y = numeric_values(wavelengths), numeric_values(record)
    if len(x) != len(y):
        raise ValueError("NIC4 wavelength/data length mismatch")
    select = (y > -1e30) & (x >= 1.35) & (x <= 2.5)
    x, y = x[select], y[select]
    if len(x) != 1672:
        raise ValueError(f"unexpected covered NIC4 point count: {len(x)}")
    delta = y[-1] - y[0]
    slope = float(np.polyfit(x, y, 1)[0])
    differences = np.diff(y)
    up, down = float(np.mean(differences > 0)), float(np.mean(differences < 0))
    direction = "upturn" if up >= down else "downturn"
    extreme_index = int(np.argmax(y) if direction == "upturn" else np.argmin(y))
    mean = float(np.mean(y))
    return {
        "method": "trend", "start": float(x[0]), "end": float(x[-1]),
        "length": float(x[-1] - x[0]), "start_val": float(y[0]), "end_val": float(y[-1]),
        "delta": float(delta), "amplitude": float(abs(delta)),
        "extreme_wavelength": float(x[extreme_index]), "extreme_val": float(y[extreme_index]),
        "linear_slope": slope, "mean_val": mean, "signed_slope": slope,
        "monotonic_fraction": max(up, down), "std": float(np.std(y)), "cv": float(np.std(y) / mean),
        "direction": direction,
    }


def semantic_cell(feature, badges):
    narrative, suffix = split_attribution(feature["semantic"])
    suffix_html = '<span class="semantic-attribution">' + html.escape(suffix) + " </span>" if suffix else ""
    return ('<td data-field="semantic"><span class="semantic-text" contenteditable="plaintext-only" spellcheck="false">'
            + html.escape(narrative) + "</span>" + suffix_html
            + ("" if suffix or not badges or badges.startswith(" ") else " ")
            + '<span class="semantic-badges">' + badges + "</span></td>")


def computed_cell(value):
    return ('<td data-field="computed_semantic"><span class="computed-text" contenteditable="plaintext-only" spellcheck="false">'
            + html.escape(value) + "</span></td>")


def replace_row(text, uid, cells_new):
    match = re.search(r'<tr data-fk="' + uid + r'"[^>]*>.*?</tr>', text, re.S)
    if not match:
        raise ValueError(f"missing card row {uid}")
    row = match.group(0)
    cells = list(CELL_RE.finditer(row))
    if len(cells) != 8:
        raise ValueError(f"unexpected cell count for {uid}")
    for index, value in sorted(cells_new.items(), reverse=True):
        field = ("wavelength", "feature_type", "role", "sentence_ids", "semantic", "computed_semantic", "geometry", "status_risks")[index]
        replacement = value if re.match(r"<td\b", value) else f'<td data-field="{field}">' + value + "</td>"
        row = row[:cells[index].start()] + replacement + row[cells[index].end():]
    return text[:match.start()] + row + text[match.end():]


def origin_badges(feature):
    native = feature.get("origin_classes", [])
    clark = feature.get("clark_origin_classes", native)
    return origin_badge(native, clark)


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
    for number, name in CARDS.items():
        paths[f"card{number}"] = card_dir / name
    before_hashes = {name: sha(path) for name, path in paths.items()}
    library = json.loads(paths["library"].read_text(encoding="utf-8"))
    band = json.loads(paths["band"].read_text(encoding="utf-8"))
    semantic = json.loads(paths["semantic"].read_text(encoding="utf-8"))
    groups = json.loads(paths["groups"].read_text(encoding="utf-8"))
    group_meta = json.loads(paths["group_meta"].read_text(encoding="utf-8"))
    calibration = json.loads(paths["calibration"].read_text(encoding="utf-8"))
    samples = {n: next(s for s in library["samples"] if s["entry"] == entry) for n, entry in ENTRIES.items()}
    features = {n: {f["uid"]: f for f in samples[n]["features"]} for n in ENTRIES}
    semantic_map = {identity(f): f for f in semantic["entries"]}
    band_map = {identity(f): f for f in band["expert_entries"]}

    if features[14]["F004"]["status"] != "ok" or features[22]["F002"]["status"] != "no_spectrum_coverage":
        raise ValueError("unexpected status precondition")
    if features[16]["F003"].get("attribution_modes") not in (None, []):
        raise ValueError("unexpected attribution mode on 016 F003")
    for (number, uid), (native, clark) in ORIGINS.items():
        feature = features[number][uid]
        if feature.get("clark_origin_classes") != clark:
            raise ValueError(f"Clark axis changed before apply on {number} {uid}")
        feature["origin_classes"] = native
        for mirror in (semantic_map[identity(feature)], band_map[identity(feature)]):
            mirror["origin_classes"] = native

    # 014 F004: geometry only; expert jarosite/weak/hedge content remains.
    f004 = features[14]["F004"]
    f004.update({"status": "geometry_unresolved", "reason": F004_REASON, "vector": {},
                 "semantic": F004_SEMANTIC, "computed_semantic": F004_COMPUTED})
    # 016 F003: source explicitly says adsorbed OR structural water.
    features[16]["F003"]["attribution_modes"] = ["or"]
    semantic_map[identity(features[16]["F003"])]["attribution_modes"] = ["or"]
    band_map[identity(features[16]["F003"])]["attribution_modes"] = ["or"]

    # 022 F002: official NIC4 coverage, trend and interval fingerprint.
    vector022 = trend_vector()
    start_text = f"{vector022['start']:.3f}".rstrip("0").rstrip(".")
    end_text = f"{vector022['end']:.3f}".rstrip("0").rstrip(".")
    computed022 = f"a feature_region interval {start_text}–{end_text} microns (slope={vector022['linear_slope']:.3f}, cv={vector022['cv']:.3f})"
    f022 = features[22]["F002"]
    f022.update({"status": "ok", "reason": "", "source": SOURCE022, "vector": vector022,
                 "computed_semantic": computed022})
    card022_original = paths["card22"].read_text(encoding="utf-8")
    card022 = {
        "sha256": sha(paths["card22"]),
        "spectra": json.loads(re.search(r"var SPECTRA = (\[.*?\]);", card022_original, re.S).group(1)),
        "handles": json.loads(re.search(r"var HANDLES = (\{.*?\});", card022_original, re.S).group(1)),
    }
    part022, error022 = make_part(f022, card022)
    if error022:
        raise ValueError(f"022 F002 fingerprint failed: {error022}")
    f022["spectral_fingerprint"] = {"status": "recorded", "reason": None,
                                     "source_card_sha256": card022["sha256"], "parts": [part022]}

    # Mirror full model fields into semantic JSON; band_kb has no status/vector/source fields.
    for number, uid in ((14, "F004"), (22, "F002")):
        feature = features[number][uid]
        mirror = semantic_map[identity(feature)]
        for field in ("status", "reason", "vector", "semantic", "computed_semantic", "source"):
            if field in feature:
                mirror[field] = copy.deepcopy(feature[field])
        band_mirror = band_map[identity(feature)]
        for field in ("semantic", "computed_semantic"):
            if field in band_mirror:
                band_mirror[field] = copy.deepcopy(feature[field])

    stats = semantic["meta"]["stats"]
    stats["total"] = len(semantic["entries"])
    stats["status"] = dict(collections.Counter(f["status"] for f in semantic["entries"]))
    stats["feature_types_ok"] = dict(collections.Counter(f["feature_type"] for f in semantic["entries"] if f["status"] == "ok"))
    stats["feature_types_all"] = dict(collections.Counter(f["feature_type"] for f in semantic["entries"]))
    stats["ok"] = sum(f["status"] == "ok" for f in semantic["entries"])
    stats["with_modifiers"] = sum(bool(f.get("modifiers")) for f in semantic["entries"])
    stats["negative"] = sum(f.get("polarity") == "absent" for f in semantic["entries"])

    with paths["semantic_csv"].open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        csv_fields = reader.fieldnames
        csv_rows = list(reader)
    for row in csv_rows:
        if row["entry"] == ENTRIES[14] and row["feature_type"] == "band" and abs(float(row["wavelength"]) - 2.257) < 1e-9:
            row["status"] = "geometry_unresolved"; row["reason"] = F004_REASON; row["semantic"] = F004_SEMANTIC
            for column in VECTOR_CSV_COLUMNS:
                row[column] = ""
        if row["entry"] == ENTRIES[22] and row["feature_type"] == "feature_region" and abs(float(row["wavelength"]) - 1.35) < 1e-9:
            row["status"] = "ok"; row["reason"] = ""
            row["record"] = SOURCE022["record"]; row["sensor"] = SOURCE022["sensor"]; row["measurement"] = SOURCE022["measurement"]
            for column in VECTOR_CSV_COLUMNS:
                row[column] = str(vector022[column]) if column in vector022 else ""

    with paths["ledger"].open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        ledger_fields = reader.fieldnames
        ledger_rows = list(reader)
    verdict_note = {(r["entry"], r["uid"]): (r.get("verdict"), r.get("note")) for r in ledger_rows}
    ledger_map = {(r["entry"], r["uid"]): r for r in ledger_rows}
    row = ledger_map[(ENTRIES[14], "F004")]
    row.update({"status": "geometry_unresolved", "reason": F004_REASON,
                "expert_semantic": F004_SEMANTIC, "computed_semantic": F004_COMPUTED, "risks": "B"})
    row = ledger_map[(ENTRIES[22], "F002")]
    row.update({"status": "ok", "reason": "", "computed_semantic": computed022, "risks": "D"})
    for (number, uid), (native, clark) in ORIGINS.items():
        ledger_map[(ENTRIES[number], uid)]["expert_origin_class"] = "|".join(native)
        ledger_map[(ENTRIES[number], uid)]["clark_origin_class"] = "|".join(clark)

    # Rebuild the affected muscovite cluster and modifier calibration from real rows.
    cluster_results = []
    for cluster in groups["白云母 muscovite"]["features"]:
        if ENTRIES[14] in cluster.get("entries", []) and abs(cluster["center"] - 2.2609) <= 0.02:
            before_n = cluster["n"]
            recompute_cluster("白云母 muscovite", cluster, semantic["entries"])
            if cluster["n"] != before_n - 1:
                raise ValueError("unexpected 014 cluster decrement")
            cluster_results.append({"center": cluster["center"], "n_before": before_n, "n_after": cluster["n"]})
    if len(cluster_results) != 1:
        raise ValueError("expected one affected muscovite cluster")
    input_rows = [f for f in semantic["entries"] if f["status"] == "ok" and f["feature_type"] == "band" and f.get("polarity") == "present"]
    group_meta["input_rows"] = len(input_rows)
    group_meta["spectral_domains"] = dict(collections.Counter(f["spectral_domain"] for f in input_rows))
    for name, item in calibration["modifiers"].items():
        rows = [f for f in semantic["entries"] if f["status"] == "ok" and f["feature_type"] == "band" and name in f.get("modifiers", [])]
        if item["n"] == len(rows):
            continue
        if name != "weak":
            raise ValueError(f"unexpected calibration drift: {name}")
        item["n"] = len(rows)
        for metric in ("depth", "width", "ratio", "abs_slope"):
            values = [f["vector"][metric] for f in rows if isinstance(f.get("vector"), dict) and isinstance(f["vector"].get(metric), (int, float))]
            q25, median, q75 = (float(x) for x in np.quantile(values, [0.25, 0.5, 0.75]))
            item["metrics"][metric] = {"n": len(values), "q25": q25, "median": median, "q75": q75}

    # Card updates, with expected visible-text deltas checked row by row.
    card_texts = {}
    expected_visibles = {}
    for number in ENTRIES:
        text = paths[f"card{number}"].read_text(encoding="utf-8")
        before = {r["uid"]: [" ".join(c.split()) for c in r["cells"]] for r in visible_rows(text)}
        expected_visibles[number] = before
        card_texts[number] = text

    # Origin-only rows: preserve all non-origin badges and prose.
    for (number, uid), (native, clark) in ORIGINS.items():
        text = card_texts[number]
        feature = features[number][uid]
        match = re.search(r'<tr data-fk="' + uid + r'"[^>]*>.*?</tr>', text, re.S)
        row = match.group(0)
        cells = list(CELL_RE.finditer(row))
        content = cells[4].group(1)
        badge_match = re.search(r'<span class="semantic-badges">(.*)</span>', content, re.S)
        badges = badge_match.group(1) if badge_match else ""
        badges = re.sub(r'\s*<span\b[^>]*(?:data-origin|data-clark-origin)[^>]*>.*?</span>', "", badges, flags=re.S).rstrip()
        badges += " " + origin_badges(feature)
        card_texts[number] = replace_row(text, uid, {4: semantic_cell(feature, badges)})
        expected_visibles[number][uid][4] = " ".join((feature["semantic"] + " " + re.sub(r"<[^>]+>", "", badges)).split())

    # 016 F003 or-mode: use one disjunctive badge rather than two independent badges.
    f003 = features[16]["F003"]
    badges = ('<span class="badge" title="专家修饰词">weak</span> '
              '<span class="badge" style="background:#e0f2e6" title="专家矿物/物相归属（析取：或）">→adsorbed_water|structural_water</span>')
    card_texts[16] = replace_row(card_texts[16], "F003", {4: semantic_cell(f003, badges)})
    expected_visibles[16]["F003"][4] = f003["semantic"] + " weak →adsorbed_water|structural_water"

    # 014 F004: downgraded semantics/geometry and provisional handle status.
    text = card_texts[14]
    handles = json.loads(re.search(r"var HANDLES = (\{.*?\});", text, re.S).group(1))
    if handles["F004"].get("status") != "ok":
        raise ValueError("unexpected 014 F004 runtime status")
    handles["F004"]["status"] = "geometry_unresolved"
    text = re.sub(r"var HANDLES = \{.*?\};", "var HANDLES = " + json.dumps(handles, ensure_ascii=False, separators=(",", ":")) + ";", text, count=1, flags=re.S)
    row_match = re.search(r'<tr data-fk="F004"[^>]*>.*?</tr>', text, re.S)
    cells = list(CELL_RE.finditer(row_match.group(0)))
    badge_match = re.search(r'<span class="semantic-badges">(.*)</span>', cells[4].group(1), re.S)
    badges = badge_match.group(1)
    text = replace_row(text, "F004", {4: semantic_cell(f004, badges), 5: computed_cell(F004_COMPUTED),
                                      6: "—" + details_html(f004),
                                      7: re.sub(r'\bok\b', "geometry_unresolved", cells[7].group(1), count=1)})
    card_texts[14] = text
    expected_visibles[14]["F004"][4] = F004_SEMANTIC + " " + re.sub(r"<[^>]+>", "", badges)
    expected_visibles[14]["F004"][5] = F004_COMPUTED
    expected_visibles[14]["F004"][6] = "—" + " ".join(html.unescape(re.sub(r"<[^>]+>", "", details_html(f004))).split())
    expected_visibles[14]["F004"][7] = "geometry_unresolved B"

    # 022 F002: data-backed region and D risk only; no single-band handles.
    f022_badges = ('<span class="badge" style="background:#e0f2e6" title="专家矿物/物相归属">→muscovite</span> '
                   '<span class="badge" style="background:#e0f2e6" title="专家矿物/物相归属">→chlorite</span> '
                   + origin_badges(features[22]["F002"]))
    geometry022 = (f"linear_slope={vector022['linear_slope']:.3f} cv={vector022['cv']:.3f} "
                   f"monotonic_fraction={vector022['monotonic_fraction']:.3f} amplitude={vector022['amplitude']:.3f}"
                   + details_html(f022))
    card_texts[22] = replace_row(card_texts[22], "F002", {4: semantic_cell(f022, f022_badges),
                                                           5: computed_cell(computed022), 6: geometry022,
                                                           7: "ok <span class=\"riskD\">D</span>"})
    expected_visibles[22]["F002"][4] = " ".join((f022["semantic"] + " " + re.sub(r"<[^>]+>", "", f022_badges)).split())
    expected_visibles[22]["F002"][5] = computed022
    expected_visibles[22]["F002"][6] = " ".join(html.unescape(re.sub(r"<[^>]+>", "", geometry022)).split())
    expected_visibles[22]["F002"][7] = "ok D"

    for number, text in card_texts.items():
        after = {r["uid"]: [" ".join(c.split()) for c in r["cells"]] for r in visible_rows(text)}
        expected = {uid: [" ".join(c.split()) for c in cells] for uid, cells in expected_visibles[number].items()}
        if after != expected:
            differences = {uid: {"expected": expected.get(uid), "actual": after.get(uid)}
                           for uid in set(expected) | set(after) if expected.get(uid) != after.get(uid)}
            raise ValueError(f"card {number} visible mismatch: " + json.dumps(differences, ensure_ascii=False)[:5000])

    index_text = paths["index"].read_text(encoding="utf-8")
    old_index = '<tr><td>22</td><td><a href="022_Muscovite+Chlorite_CU91-253D.html">Muscovite+Chlorite CU91-253D</a></td><td>SoilsAndMixtures</td><td>5</td><td>C×2 D×2 E×2</td></tr>'
    new_index = old_index.replace("C×2 D×2 E×2", "C×1 D×2 E×2")
    if old_index not in index_text:
        raise ValueError("index row 022 not found")
    index_text = index_text.replace(old_index, new_index, 1)
    old_global = "{'A': 19, 'B': 189, 'C': 157, 'D': 122, 'E': 98, 'excluded': 39}"
    new_global = "{'A': 19, 'B': 189, 'C': 156, 'D': 122, 'E': 98, 'excluded': 39}"
    if old_global not in index_text:
        raise ValueError("global index risk summary not found")
    index_text = index_text.replace(old_global, new_global, 1)

    if {(r["entry"], r["uid"]): (r.get("verdict"), r.get("note")) for r in ledger_rows} != verdict_note:
        raise ValueError("ledger verdict/note changed")
    csv_stream = io.StringIO(newline="")
    writer = csv.DictWriter(csv_stream, fieldnames=csv_fields, lineterminator="\n")
    writer.writeheader(); writer.writerows(csv_rows)
    ledger_stream = io.StringIO(newline="")
    writer = csv.DictWriter(ledger_stream, fieldnames=ledger_fields, lineterminator="\n")
    writer.writeheader(); writer.writerows(ledger_rows)
    writes = {
        paths["library"]: json.dumps(library, ensure_ascii=False, indent=1) + "\n",
        paths["band"]: json.dumps(band, ensure_ascii=False, indent=1) + "\n",
        paths["semantic"]: json.dumps(semantic, ensure_ascii=False, indent=1) + "\n",
        paths["semantic_csv"]: csv_stream.getvalue(), paths["ledger"]: ledger_stream.getvalue(),
        paths["groups"]: json.dumps(groups, ensure_ascii=False, indent=1) + "\n",
        paths["group_meta"]: json.dumps(group_meta, ensure_ascii=False, indent=1) + "\n",
        paths["calibration"]: json.dumps(calibration, ensure_ascii=False, indent=1) + "\n",
        paths["index"]: index_text,
    }
    for number, text in card_texts.items():
        writes[paths[f"card{number}"]] = text
    after_hashes = {name: hashlib.sha256(writes[path].encode("utf-8")).hexdigest() for name, path in paths.items()}
    report = {
        "mode": "applied" if args.apply else "dry-run",
        "changes": {
            "014": "F004 geometry_unresolved; F002/F003 full native origins",
            "015": "F003/F004 full native origins",
            "016": "F002 full native origin; F003 or-mode",
            "022": "F002 ok with official NIC4 source/trend/recorded fingerprint and D risk; F003 full native origin",
        },
        "counts": {
            "features": 1394, "ok": stats["ok"], "geometry_unresolved": stats["status"].get("geometry_unresolved"),
            "no_spectrum_coverage": stats["status"].get("no_spectrum_coverage"),
            "group_input_rows": group_meta["input_rows"], "weak_calibration_n": calibration["modifiers"]["weak"]["n"],
            "fingerprint_points_added": part022["point_count"], "handles": 1094,
            "risk_C": "157->156", "other_risks": "unchanged",
        },
        "cluster_rebuilds": cluster_results,
        "unchanged": ["all other cards/features", "Clark origins", "feature counts", "handles", "verdict/note", "F001 022 no_spectrum_coverage"],
        "sha256_before": before_hashes, "sha256_after": after_hashes,
    }
    if args.apply:
        for path, content in writes.items():
            path.write_text(content, encoding="utf-8", newline="")
        actual = {name: sha(path) for name, path in paths.items()}
        if actual != after_hashes:
            raise ValueError("post-write hashes differ from dry-run after-state")
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="")
    print(json.dumps({"mode": report["mode"], "counts": report["counts"], "cluster_rebuilds": cluster_results}, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
