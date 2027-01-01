#!/usr/bin/env python3
"""Apply dual origin axes: database-native labels plus Clark-1999 normalized labels."""

import argparse
import csv
import hashlib
import json
import re
import zipfile
from pathlib import Path


ENTRY_189 = "Alunite RES12 NA78% Syn 450C"
# These were false lexical/cross-sentence hits, not valid native labels.
SUPPRESS_NATIVE = {
    ("Hydrated Volcanic Glass CU01-4A", "F004"),
    ("Phthalocyaninie_blue GDS799", "F001"),
    ("Phthalocyaninie_blue GDS799", "F002"),
    ("Verdigris GDS789", "F001"),
    ("Verdigris GDS789", "F002"),
}
# These are true cross-sentence corrections; the corrected value is also the native label.
KEEP_CORRECTED = {
    ("Muscovite+Chlorite CU91-253D", "F001"),
    ("Kalun+kaol+gth mv2-ar3", "F001"),
    ("Actinolite-Tremolit BR93-22C", "F001"),
    ("Actinolite-Tremolit BR93-5A", "F001"),
    ("Illite CU00-5B Hi-Al+Quartz", "F001"),
    ("MedHi Al-muscovite +others CU91-252D", "F002"),
    ("Acetylene MTG", "F003"),
}
DISPLAY = {
    "electronic": "电子过程",
    "vibrational": "振动过程",
    "vibration": "振动",
    "rotation": "转动",
    "stretch": "伸缩",
    "stretching": "伸缩",
    "bend": "弯曲",
    "bending": "弯曲",
    "fundamental": "基频",
    "overtone": "倍频",
    "combination": "组合",
    "complex": "混合成因",
}
NOTE = '<div class="origin-note">双轴成因口径：原生为数据库/专家细分类；complex 表示复合/重叠谱带形态；Clark 为电子/振动及基频/倍频/组合规范层。</div>'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_original_library(zip_path):
    with zipfile.ZipFile(zip_path) as archive:
        return json.loads(archive.read("spectral_core_20261023/sample_parse_library.json"))["samples"]


def display_codes(codes):
    return "、".join(DISPLAY.get(code, code) for code in codes)


def origin_badge(native, clark):
    if not native and not clark:
        return ""
    output = ""
    if native == clark and native:
        for code in native:
            label = display_codes([code])
            output += f' <span class="badge origin-badge" style="background:#fdf0d8" title="原生与 Clark 口径一致" data-origin="{code}" data-clark-origin="{code}">成因:{label}</span>'
        return output
    for code in native:
        label = display_codes([code])
        output += f' <span class="badge origin-badge" style="background:#fdf0d8" title="数据库原生精细成因分类" data-origin="{code}">原生:{label}</span>'
    for code in clark:
        label = display_codes([code])
        output += f' <span class="badge origin-badge" style="background:#eef4fb" title="Clark 1999 规范成因层" data-clark-origin="{code}">Clark:{label}</span>'
    return output


def update_card(path, uid, native, clark, shape_note=None):
    text = path.read_text(encoding="utf-8")
    start = text.find(f'<tr data-fk="{uid}"')
    if start < 0:
        raise ValueError(f"{path.name}: {uid} not found")
    end = text.find("</tr>", start)
    original = text[start:end]
    row = re.sub(r'\s*<span class="badge origin-badge"[^>]*>[^<]*</span>', "", original)
    row = re.sub(r'\s*<span class="badge"[^>]*data-shape="[^"]+"[^>]*>[^<]*</span>', "", row)
    parts = row.split("</td>")
    parts[4] += origin_badge(native, clark)
    if shape_note:
        parts[4] += f' <span class="badge" style="background:#fdf6e3" title="谱带形态（非独立成因）" data-shape="{shape_note}">形态:复合带</span>'
    row = "</td>".join(parts)
    if row == original:
        return False
    path.write_text(text[:start] + row + text[end:], encoding="utf-8", newline="")
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--zip", type=Path, default=Path(__file__).resolve().parents[1] / "spectral_core.zip")
    parser.add_argument("--report", type=Path, default=Path(__file__).resolve().parents[1] / "reports" / "dual_origin_axes_applied.json")
    parser.add_argument("--corrections", type=Path, default=Path(__file__).resolve().parents[1] / "reports" / "origin_corrections_applied.json")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    root = args.root
    paths = {
        "band_kb": root / "band_kb.json",
        "semantic": root / "semantic_feature_table.json",
        "library": root / "sample_parse_library.json",
        "ledger": root / "parse_review_ledger.csv",
    }
    before = {name: sha(path) for name, path in paths.items()}
    original_samples = load_original_library(args.zip)
    original_features = {(sample["entry"], feature["uid"]): feature.get("origin_classes", []) for sample in original_samples for feature in sample["features"]}
    clark_features = {key: list(value) for key, value in original_features.items()}
    corrections = json.loads(args.corrections.read_text(encoding="utf-8"))
    for target in corrections["targets"]:
        clark_features[(target["entry"], target["uid"])] = list(target["origin_classes"])

    library = json.loads(paths["library"].read_text(encoding="utf-8"))
    axis_map = {}
    for sample in library["samples"]:
        for feature in sample["features"]:
            key = (sample["entry"], feature["uid"])
            clark = clark_features.get(key, [])
            native = original_features.get(key, clark)
            if key in SUPPRESS_NATIVE:
                native = []
            elif key in KEEP_CORRECTED:
                native = clark
            elif key == (ENTRY_189, "F005"):
                native = ["vibrational"]
                clark = ["vibrational"]
                feature["shape_notes"] = sorted(set(feature.get("shape_notes", []) + ["complex"]))
            if native or clark:
                feature["origin_classes"] = native
                feature["clark_origin_classes"] = clark
            else:
                feature["origin_classes"] = []
                feature.pop("clark_origin_classes", None)
            axis_map[key] = (native, clark, feature.get("shape_notes", []))

    if args.apply:
        paths["library"].write_text(json.dumps(library, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        mention_map = {}
        for sample in library["samples"]:
            for feature in sample["features"]:
                mention_map[(sample["entry"], tuple(feature.get("mention_ids", [])), feature.get("wavelength"), feature.get("feature_type"))] = (feature.get("origin_classes", []), feature.get("clark_origin_classes", []), feature.get("shape_notes", []))
        for filename, key in (("band_kb", "expert_entries"), ("semantic", "entries")):
            data = json.loads(paths[filename].read_text(encoding="utf-8"))
            for feature in data[key]:
                marker = (feature["entry"], tuple(feature.get("mention_ids", [])), feature.get("wavelength"), feature.get("feature_type"))
                if marker not in mention_map:
                    continue
                native, clark, shape_notes = mention_map[marker]
                feature["origin_classes"] = native
                if clark:
                    feature["clark_origin_classes"] = clark
                else:
                    feature.pop("clark_origin_classes", None)
                feature["shape_notes"] = shape_notes
            paths[filename].write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

        ledger_path = paths["ledger"]
        with ledger_path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
            fieldnames = list(rows[0].keys())
        if "clark_origin_class" not in fieldnames:
            fieldnames.append("clark_origin_class")
        for row in rows:
            native, clark, _shape_notes = axis_map.get((row["entry"], row["uid"]), ([], [], []))
            row["expert_origin_class"] = ",".join(native)
            row["clark_origin_class"] = ",".join(clark)
        with ledger_path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fieldnames, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)

        card_dir = root / "sample_parse_cards_20261022" / "sample_parse_cards"
        card_by_entry = {}
        for card in card_dir.glob("[0-9][0-9][0-9]_*.html"):
            text = card.read_text(encoding="utf-8")
            match = re.search(r'<body data-sample="([^"]+)"', text)
            if match:
                card_by_entry[match.group(1)] = card
        changed_cards = set()
        for (entry, uid), (native, clark, shape_notes) in axis_map.items():
            card = card_by_entry.get(entry)
            if not card:
                continue
            if update_card(card, uid, native, clark, "complex" if "complex" in shape_notes else None):
                changed_cards.add(card.name)
        for card in card_by_entry.values():
            text = card.read_text(encoding="utf-8")
            updated = re.sub(r'<div class="origin-note">.*?</div>', NOTE, text)
            if updated != text:
                card.write_text(updated, encoding="utf-8", newline="")
                changed_cards.add(card.name)
    else:
        changed_cards = set()

    differences = sum(1 for native, clark, _shape_notes in axis_map.values() if native != clark)
    report = {
        "mode": "apply" if args.apply else "dry-run",
        "features_with_dual_axes": len(axis_map),
        "features_where_axes_differ": differences,
        "changed_cards": sorted(changed_cards),
        "sha256_before": before,
        "sha256_after": {name: sha(path) for name, path in paths.items()},
    }
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"mode": report["mode"], "features_with_dual_axes": len(axis_map), "different": differences, "changed_cards": len(changed_cards)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    raise SystemExit(main())
