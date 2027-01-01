#!/usr/bin/env python3
"""Build a read-only audit packet for extracted numeric propositions.

The packet binds each frozen numeric check to its immutable source sentence and
same-sentence library features. It does not adjudicate scientific meaning and
never writes to the main library.
"""
import argparse
import collections
import csv
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
NUM = re.compile(r"(\d+(?:\.\d+)?)\s*(?:µm|microns?|um|µ)\b", re.I)
RANGE_CUE = re.compile(r"\bto\b|\bbetween\b|–|—|\bfrom\b", re.I)
NUMBER = r"\d+(?:\.\d+)?"
UNIT = r"(?:µm|microns?|um|µ)\b"
NUMERIC_RANGE = re.compile(
    rf"(?:\bbetween\s+{NUMBER}(?:\s*{UNIT})?\s+(?:and|to)\s+{NUMBER}\s*{UNIT}"
    rf"|\bfrom\s+{NUMBER}(?:\s*{UNIT})?\s+to\s+{NUMBER}\s*{UNIT}"
    rf"|{NUMBER}\s*(?:{UNIT})?\s*(?:–|—|-)\s*{NUMBER}\s*{UNIT}"
    rf"|{NUMBER}\s*{UNIT}\s+to\s+{NUMBER}\s*{UNIT})",
    re.I,
)
RELATIVE = re.compile(
    r"\bratio\b|\bdeeper\b|\bstronger\b|\bweaker\b|\bshallower\b|"
    r"\bcompared\b|\brelative\b|\btimes\b|\bthan\b",
    re.I,
)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def content_sha256(library):
    value = dict(library)
    value.pop("version_control", None)
    serialized = json.dumps(value, ensure_ascii=False, indent=1) + "\n"
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def feature_projection(feature):
    return {
        key: feature.get(key)
        for key in (
            "uid", "wavelength", "feature_type", "polarity", "modifiers",
            "attributions", "attribution_modes", "interval", "status", "reason",
            "sentence_ids", "semantic", "computed_semantic",
        )
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", type=Path, required=True, help="frozen replay directory containing checks.json and summary.json")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    replay = args.replay.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    library_path = ROOT / "sample_parse_library.json"
    library = json.loads(library_path.read_text(encoding="utf-8"))
    samples = {sample["entry"]: sample for sample in library["samples"]}
    checks_path = replay / "checks.json"
    summary_path = replay / "summary.json"
    checks = json.loads(checks_path.read_text(encoding="utf-8"))
    frozen_summary = json.loads(summary_path.read_text(encoding="utf-8"))
    frozen_revision = frozen_summary["library_revision"]
    history = library["version_control"]["history"]
    frozen_event = next((event for event in history if event["revision"] == frozen_revision), None)
    if frozen_event is None:
        raise ValueError(f"frozen revision {frozen_revision} is absent from current version history")
    expected_content_hash = frozen_event["new_sha256"]
    current_content_hash = content_sha256(library)
    if current_content_hash != expected_content_hash:
        raise ValueError("scientific library content differs from the frozen replay; refusing to bind the audit")
    later_events = [event for event in history if event["revision"] > frozen_revision]
    if any(event["new_sha256"] != expected_content_hash for event in later_events):
        raise ValueError("a later revision changed scientific library content; refusing to bind the audit")
    current_revision = library["version_control"]["revision"]

    extracted = []
    skipped = []
    for entry, value in checks.items():
        sample = samples[entry]
        for check in value["checks"]:
            rule = check["rule"]
            if rule not in ("tentative_or_absence_verification", "range_reference_skipped"):
                continue
            sid = check["sentence"]
            category, tone, text = value["sentences"][sid]
            same_sentence_features = [
                feature_projection(feature)
                for feature in sample["features"]
                if sid in (feature.get("sentence_ids") or [])
            ]
            row = {
                "entry": entry,
                "sentence_id": sid,
                "target_um": check["wavelength"],
                "sentence_class": category,
                "sentence_tone": tone,
                "source_text": text,
                "same_sentence_features": same_sentence_features,
                "numeric_range_pattern_present": bool(NUMERIC_RANGE.search(text)),
                "relative_comparison_cue": bool(RELATIVE.search(text)),
                "range_cues": RANGE_CUE.findall(text),
                "audit_status": "pending_scientific_review",
                "automatic_writeback": False,
            }
            if rule == "tentative_or_absence_verification":
                row["audit_id"] = f"E{len(extracted) + 1:03d}"
                row["quality_filtered"] = check["quality_filtered"]
                row["curves"] = check["curves"]
                extracted.append(row)
            else:
                row["audit_id"] = f"S{len(skipped) + 1:03d}"
                row["extractor_note"] = check["note"]
                row["possible_non_range_to_trigger"] = (
                    any(cue.lower() == "to" for cue in RANGE_CUE.findall(text))
                    and not NUMERIC_RANGE.search(text)
                )
                skipped.append(row)

    packet = {
        "schema": "numeric-proposition-audit/1.0",
        "source": {
            "frozen_library_revision": frozen_revision,
            "current_library_revision": current_revision,
            "metadata_only_revision_difference": current_revision != frozen_revision,
            "frozen_scientific_content_sha256": expected_content_hash,
            "current_scientific_content_sha256": current_content_hash,
            "current_library_file_sha256": sha256(library_path),
            "frozen_library_file_sha256": frozen_summary["input_sha256"]["sample_parse_library.json"],
            "checks_sha256": sha256(checks_path),
            "frozen_summary_sha256": sha256(summary_path),
        },
        "boundary": (
            "AI-assisted pre-audit packet only. Scientific labels require expert confirmation. "
            "The main library and adjudications are read-only inputs."
        ),
        "extracted": extracted,
        "skipped": skipped,
    }
    (out / "audit_packet.json").write_text(
        json.dumps(packet, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for name, rows in (("extracted.csv", extracted), ("skipped.csv", skipped)):
        fields = [
            "audit_id", "entry", "sentence_id", "target_um", "sentence_class",
            "sentence_tone", "numeric_range_pattern_present", "relative_comparison_cue",
            "possible_non_range_to_trigger", "audit_status", "source_text",
            "same_sentence_feature_uids", "same_sentence_feature_wavelengths",
        ]
        with (out / name).open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                output = dict(row)
                output["possible_non_range_to_trigger"] = row.get("possible_non_range_to_trigger", "")
                output["same_sentence_feature_uids"] = ";".join(
                    feature["uid"] for feature in row["same_sentence_features"]
                )
                output["same_sentence_feature_wavelengths"] = ";".join(
                    str(feature["wavelength"]) for feature in row["same_sentence_features"]
                )
                writer.writerow(output)
    summary = {
        "frozen_library_revision": frozen_revision,
        "current_library_revision": current_revision,
        "metadata_only_revision_difference": current_revision != frozen_revision,
        "scientific_content_sha256": current_content_hash,
        "extracted": len(extracted),
        "skipped": len(skipped),
        "unique_extracted_sentences": len({(row["entry"], row["sentence_id"]) for row in extracted}),
        "unique_skipped_sentences": len({(row["entry"], row["sentence_id"]) for row in skipped}),
        "extracted_classes": dict(collections.Counter(row["sentence_class"] for row in extracted)),
        "extracted_tones": dict(collections.Counter(row["sentence_tone"] for row in extracted)),
        "extracted_with_relative_cue": sum(row["relative_comparison_cue"] for row in extracted),
        "extracted_with_numeric_range_pattern": sum(row["numeric_range_pattern_present"] for row in extracted),
        "skipped_without_numeric_range_pattern": sum(not row["numeric_range_pattern_present"] for row in skipped),
        "skipped_possible_non_range_to_trigger": sum(row["possible_non_range_to_trigger"] for row in skipped),
        "pending_scientific_review": len(extracted) + len(skipped),
        "automatic_writeback": False,
    }
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
