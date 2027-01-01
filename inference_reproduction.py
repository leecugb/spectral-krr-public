#!/usr/bin/env python3
"""Run the evidence-gating checks without touching the library.

Example:
    python -I inference_reproduction.py --out reports/inference-rev1103-r1

The output directory must not already exist. Optional semantic retrieval is
disabled deliberately: the scientific replay uses local spectra and rules only.
"""
import argparse
import collections
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))
import mechanism_audit as mechanism
import spectral_inference as SI
import spectral_reasoning as SR


def sha_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def content_sha256(library):
    value = dict(library)
    value.pop("version_control", None)
    serialized = json.dumps(value, ensure_ascii=False, indent=1) + "\n"
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    parser.add_argument("--expected-library-revision", type=int)
    parser.add_argument("--expected-content-sha256", help="scientific content hash excluding version_control")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)

    library_path = ROOT / "sample_parse_library.json"
    library = json.loads(library_path.read_bytes())
    revision = library["version_control"]["revision"]
    if args.expected_library_revision is not None and revision != args.expected_library_revision:
        raise ValueError(f"library revision {revision} != expected {args.expected_library_revision}")
    scientific_content_sha256 = content_sha256(library)
    if args.expected_content_sha256 is not None and scientific_content_sha256 != args.expected_content_sha256:
        raise ValueError(f"scientific content {scientific_content_sha256} != expected {args.expected_content_sha256}")
    samples = {sample["entry"]: sample for sample in library["samples"]}
    cards = sorted(path for path in mechanism.CARD_DIR.glob("*.html") if path.name != "index.html")

    mechanism.SEMANTIC = None
    results = {}
    errors = []
    for card in cards:
        match = re.search(r'data-sample="([^"]+)"', card.read_text(encoding="utf-8"))
        if not match or match.group(1) not in samples:
            errors.append({"card": card.name, "error": "missing or unknown sample"})
            continue
        entry = match.group(1)
        if entry in results:
            errors.append({"card": card.name, "error": "duplicate sample"})
            continue
        try:
            result = mechanism.analyze_card(card, samples[entry])
            results[entry] = {
                "checks": result["mechanism_checks"],
                "sentences": {
                    sentence["id"]: [sentence["class"], sentence["tone"], sentence["text"]]
                    for sentence in result["sentences"]
                },
            }
        except Exception as error:
            errors.append({"card": card.name, "error": str(error)})
    if errors or results.keys() != samples.keys():
        raise RuntimeError(f"card replay failed complete coverage: {errors}; missing={sorted(samples.keys() - results.keys())}")

    pairs = []
    water = []
    mica = []
    for entry, value in results.items():
        for check in value["checks"]:
            if "curves" in check:
                summary = SI.summarize_curve_evidence(check["curves"])
                curves = check["curves"]
                category, tone, text = value["sentences"][check["sentence"]]
                pairs.append({
                    "entry": entry,
                    "sid": check["sentence"],
                    "target": check["wavelength"],
                    "category": category,
                    "tone": tone,
                    "raw": summary["raw_grade"],
                    "filtered": summary["filtered_grade"],
                    "all_curves": summary["all_curves_grade"],
                    "curves": summary["curve_count"],
                    "ok": summary["ok_count"],
                    "peak": summary["raw_depth"],
                    "status": summary["dominant_status"],
                    "text": text,
                })
            elif "measured" in check:
                water.append(sum(value is not None for value in check["measured"].values()))
            elif "inferred_structure" in check:
                hits = SI.mica_window_hits(check["band_positions_2.0_2.5"])
                mica.append((hits, check, entry))

    (out / "checks.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    with (out / "pairs.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(pairs[0]))
        writer.writeheader()
        writer.writerows(pairs)
    with (out / "review.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["sample", "trigger", "sentence", "target_um", "observed_centres_um", "depths", "record_status_or_original_candidate"])
        for row in pairs:
            if row["raw"] == row["filtered"]:
                continue
            check = next(check for check in results[row["entry"]]["checks"] if check.get("sentence") == row["sid"] and check.get("wavelength") == row["target"] and "curves" in check)
            curves = check["curves"]
            writer.writerow([row["entry"], "quality", row["sid"], row["target"], [record["band_pos"] for record in curves], [record["depth"] for record in curves], [record["status"] for record in curves]])
        for hits, check, entry in mica:
            if hits["both"]:
                writer.writerow([entry, "both_windows", "", "", check["band_positions_2.0_2.5"], "", check["inferred_structure"]])

    negative = [
        (entry, sid)
        for entry, value in results.items()
        for sid, (category, tone, text) in value["sentences"].items()
        if category == "absence_statement"
    ]
    card_hashes = {card.name: sha_file(card) for card in cards}
    reasoning = SR.run(results)
    (out / "candidates.json").write_text(json.dumps(reasoning["candidates"], ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "evolution_actions.json").write_text(json.dumps(reasoning["evolution_actions"], ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "meta_review.json").write_text(json.dumps(reasoning["meta_review"], ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {
        "library_revision": revision,
        "scientific_content_sha256": scientific_content_sha256,
        "input_sha256": {
            "sample_parse_library.json": sha_file(library_path),
            "expert_adjudications.json": sha_file(ROOT / "expert_adjudications.json"),
            "mechanism_audit.py": sha_file(ROOT / "mechanism_audit.py"),
            "spectral_inference.py": sha_file(ROOT / "spectral_inference.py"),
            "spectral_reasoning.py": sha_file(ROOT / "spectral_reasoning.py"),
            "skills/spectral-features/analyze.py": sha_file(ROOT / "skills" / "spectral-features" / "analyze.py"),
            "cards_canonical_json": hashlib.sha256(json.dumps(card_hashes, sort_keys=True).encode("utf-8")).hexdigest(),
        },
        "samples": len(results),
        "checks": dict(collections.Counter(check["rule"] for value in results.values() for check in value["checks"])),
        "samples_with_pairs": len({row["entry"] for row in pairs}),
        "sentences_with_pairs": len({(row["entry"], row["sid"]) for row in pairs}),
        "pairs": len(pairs),
        "raw_positive": sum(row["raw"] >= 1 for row in pairs),
        "filtered_positive": sum(row["filtered"] >= 1 for row in pairs),
        "changed": sum(row["raw"] != row["filtered"] for row in pairs),
        "changed_entries": len({row["entry"] for row in pairs if row["raw"] != row["filtered"]}),
        "changed_status": dict(collections.Counter(row["status"] for row in pairs if row["raw"] != row["filtered"])),
        "multi_curve": sum(row["curves"] > 1 for row in pairs),
        "multi_curve_at_least_one_positive": sum(row["curves"] > 1 and row["filtered"] >= 1 for row in pairs),
        "multi_curve_all_positive": sum(row["curves"] > 1 and row["all_curves"] >= 1 for row in pairs),
        "water_readable_windows": dict(collections.Counter(str(value) for value in water)),
        "mica": {
            "total": len(mica),
            "both_windows": sum(hits["both"] for hits, check, entry in mica),
            "only_aloh": sum(hits["aloh"] and not hits["mgoh"] for hits, check, entry in mica),
            "only_mgoh": sum(hits["mgoh"] and not hits["aloh"] for hits, check, entry in mica),
            "neither": sum(not hits["aloh"] and not hits["mgoh"] for hits, check, entry in mica),
        },
        "negative_sentences": len(negative),
        "negative_sentences_with_numeric_pairs": sum(any(row["entry"] == entry and row["sid"] == sid for row in pairs) for entry, sid in negative),
        "reasoning": reasoning["meta_review"],
        "boundary": "These are reproducibility and evidence-provenance results, not mineral-attribution accuracy.",
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
