#!/usr/bin/env python3
"""Read-only integrity audit for valid fingerprints and their expert semantics."""
import argparse
import collections
import hashlib
import html
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from card_audit import adjudication_common as AC
from card_audit.fingerprint_availability import fingerprint_available
import fingerprint_match as FM
import review_context as RC

SCHEMA = "valid-fingerprint-semantic-integrity-audit/1.0"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def nearest(values, target):
    return min(range(len(values)), key=lambda index: (abs(values[index] - target), index))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def json_variable(text, name, default=None):
    try:
        return AC.json_variable(text, name)
    except (ValueError, json.JSONDecodeError):
        return default


def card_fingerprints(text):
    output = {}
    for row_match in FM.ROW_RE.finditer(text):
        uid = row_match.group("uid")
        pre = FM.PRE_RE.search(row_match.group(0))
        if pre:
            output[uid] = json.loads(html.unescape(pre.group(1)))
    return output


def audit(library_path, cards_dir, ledger_path, run_dir, usgs_dir):
    library = json.loads(library_path.read_text(encoding="utf-8"))
    references = json.loads((run_dir / "calibration_references.json").read_text(encoding="utf-8"))
    evaluations = json.loads((run_dir / "calibration_evaluations.json").read_text(encoding="utf-8"))
    summary = json.loads((run_dir / "calibration_summary.json").read_text(encoding="utf-8"))
    issues = []

    def add(code, entry=None, uid=None, detail=None, severity="error"):
        issues.append({"severity": severity, "code": code, "entry": entry, "uid": uid, "detail": detail})

    samples = {sample["entry"]: sample for sample in library["samples"]}
    feature_rows = [(sample["entry"], feature) for sample in library["samples"] for feature in sample.get("features") or []]
    current_ids = [(entry, feature["uid"]) for entry, feature in feature_rows]
    features = {(entry, feature["uid"]): feature for entry, feature in feature_rows}
    if len(current_ids) != len(features):
        add("duplicate_current_library_identity", detail="current (entry,uid) identities are not unique")
    reference_ids = [(row["identity"]["entry"], row["identity"]["uid"]) for row in references]
    evaluation_ids = [(row["identity"]["entry"], row["identity"]["uid"]) for row in evaluations]
    reference_map = {(row["identity"]["entry"], row["identity"]["uid"]): row for row in references}
    evaluation_map = {(row["identity"]["entry"], row["identity"]["uid"]): row for row in evaluations}
    if len(reference_ids) != len(reference_map):
        add("duplicate_valid_reference_identity")
    if reference_ids != evaluation_ids:
        add("reference_evaluation_identity_order_mismatch")
    if set(reference_ids) - set(current_ids):
        add("noncurrent_valid_reference_identity", detail=sorted(set(reference_ids) - set(current_ids)))
    card_paths = {}
    for path in cards_dir.glob("*.html"):
        text = path.read_text(encoding="utf-8")
        match = re.search(r'data-sample="([^"]+)"', text)
        if match:
            card_paths[html.unescape(match.group(1))] = (path, text)
    # Independently mirror supportsManualFingerprint, without using the
    # calibration module's type list. Ratio rows have no individual checkbox.
    js = (ROOT / "card_audit/workbench/core.js").read_text(encoding="utf-8")
    types = re.search(r"var MANUAL_FINGERPRINT_TYPES\s*=\s*\{([^}]+)\}", js)
    if not types:
        raise ValueError("manual checkbox types unavailable in core.js")
    supported = set(re.findall(r"(\w+)\s*:\s*true\b", types[1])) - {"ratio"}
    checked = set()
    explicit = set()
    for sample in library["samples"]:
        entry = sample["entry"]
        if entry not in card_paths:
            add("current_card_missing", entry)
            continue
        text = card_paths[entry][1]
        rows = {m["uid"]: m[0] for m in FM.ROW_RE.finditer(text)}
        handles = json_variable(text, "HANDLES", {})
        availability = json_variable(text, "FINGERPRINT_AVAILABILITY", {})
        embedded = card_fingerprints(text)
        for feature in sample.get("features") or []:
            uid = feature["uid"]
            cells = re.findall(r"<td\b[^>]*>(.*?)</td>", rows.get(uid, ""), re.S)
            if len(cells) < 7:
                add("geometry_row_missing", entry, uid)
                continue
            kind = html.unescape(re.sub(r"<[^>]*>", "", cells[1])).strip().lower()
            if kind != feature.get("feature_type"):
                add("card_library_feature_type_mismatch", entry, uid)
            if kind not in supported:
                continue
            if uid in availability:
                actual = availability[uid] is True
            elif uid in handles:
                actual = True
            else:
                payload = embedded.get(uid) or {}
                actual = payload.get("status") == "recorded" and bool(payload.get("parts"))
            if actual:
                checked.add((entry, uid))
                if feature.get("fingerprint_available") is True:
                    explicit.add((entry, uid))
    checked_in_refs = {key for key in reference_map if key in checked}
    for key in sorted(checked - checked_in_refs):
        add("checked_fingerprint_missing_from_valid_reference", *key)
    ledger = RC.ReviewLedger(ledger_path)
    contexts = {entry: RC.load_adjudication_context(library, entry, ledger) for entry in samples}
    expected = checked
    if set(reference_ids) != expected:
        for key in sorted(expected - set(reference_ids)):
            add("expected_valid_reference_missing", *key)
        for key in sorted(set(reference_ids) - expected):
            add("unexpected_valid_reference_present", *key)
    endpoint_offset_part_count = 0
    max_endpoint_sample_offset = 0.0
    nearest_index_matches = 0
    card_sample_points_matches = 0
    for key, reference in reference_map.items():
        feature = features[key]
        if reference.get("expert_feature_validity") != "valid_spectral_feature" or reference.get("feature_validity_unresolved"):
            add("feature_validity_flag_inconsistent", *key)
        if reference.get("expert_semantic_validity") != "valid_expert_semantics" or reference.get("semantic_validity_unresolved"):
            add("semantic_validity_flag_inconsistent", *key)
        if reference["source_proposition"].get("expert_semantic_validity") != "valid_expert_semantics":
            add("source_proposition_validity_missing", *key)
        for candidate in reference["source_proposition"].get("attribution_candidates") or []:
            if candidate.get("state") != "expert_adjudicated_semantic_candidate_not_independently_verified" or candidate.get("unique_H_confirmed") is not False:
                add("attribution_validity_boundary_inconsistent", *key)
        if len(reference.get("feature_validity_basis") or []) == 0:
            add("feature_validity_basis_missing", *key)
        if reference["source_record"]["sensor"] != (feature.get("source") or {}).get("sensor") and reference["source_record"].get("record_mapping_basis") == "feature_source_record":
            add("reference_source_sensor_mismatch", *key)
        library_parts = (feature.get("spectral_fingerprint") or {}).get("parts") or []
        reference_parts = reference.get("fingerprint_parts") or []
        if len(library_parts) != len(reference_parts):
            add("reference_fingerprint_part_count_mismatch", *key)
        for index, part in enumerate(library_parts):
            if index >= len(reference_parts):
                break
            for field in ("role", "source_uid", "curve", "sensor", "left", "right", "point_count", "sha256"):
                if reference_parts[index].get(field) != part.get(field):
                    add("reference_fingerprint_part_field_mismatch", *key, detail={"part": index, "field": field})
        seen_hashes = set()
        for index, part in enumerate(library_parts):
            points = part.get("points") or []
            if len(points) < 2:
                add("fingerprint_points_insufficient", *key, detail=index)
                continue
            try:
                xy = [(float(point[0]), float(point[1])) for point in points]
            except (TypeError, ValueError, IndexError):
                add("fingerprint_points_non_numeric", *key, detail=index)
                continue
            if any(not finite(x) or not finite(y) for x, y in xy):
                add("fingerprint_points_non_finite", *key, detail=index)
            if any(xy[i][0] >= xy[i + 1][0] for i in range(len(xy) - 1)):
                add("fingerprint_axis_not_strictly_increasing", *key, detail=index)
            if not finite(part.get("left")) or not finite(part.get("right")) or not part["left"] < part["right"]:
                add("fingerprint_interval_invalid", *key, detail=index)
            else:
                offset = max(abs(part["left"] - xy[0][0]), abs(part["right"] - xy[-1][0]))
                max_endpoint_sample_offset = max(max_endpoint_sample_offset, offset)
                if offset > 1e-6:
                    endpoint_offset_part_count += 1
            if part.get("point_count") != len(points):
                add("fingerprint_point_count_mismatch", *key, detail={"part": index, "declared": part.get("point_count"), "actual": len(points)})
            payload = {field: value for field, value in part.items() if field != "sha256"}
            actual_hash = hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()
            if part.get("sha256") != actual_hash:
                add("fingerprint_part_sha256_mismatch", *key, detail=index)
            if part.get("sha256") in seen_hashes:
                add("duplicate_fingerprint_part_hash_within_feature", *key, detail=index)
            seen_hashes.add(part.get("sha256"))
        for candidate in reference["source_proposition"].get("attribution_candidates") or []:
            if not candidate.get("label"):
                add("empty_attribution_label", *key)

    # Card surfaces were loaded above for effective runtime-checkbox coverage.
    card_runtime_valid = 0
    embedded_fingerprint_matches = 0
    card_sample_hash_matches = 0
    availability_matches = 0
    handles_checked = 0
    for key in sorted(reference_map):
        entry, uid = key
        feature = features[key]
        if entry not in card_paths:
            add("current_card_missing", entry, uid)
            continue
        path, text = card_paths[entry]
        try:
            spectra = json_variable(text, "SPECTRA", [])
            handles = json_variable(text, "HANDLES", {})
            availability = json_variable(text, "FINGERPRINT_AVAILABILITY", {})
            polarities = json_variable(text, "FEATURE_POLARITIES", {})
            statuses = json_variable(text, "FEATURE_STATUSES", {})
            baseline = json_variable(text, "REVIEW_BASELINE", {})
            embedded = card_fingerprints(text)
        except Exception as error:
            add("card_runtime_parse_error", entry, uid, str(error))
            continue
        handle = handles.get(uid)
        expected_availability = fingerprint_available(feature, handle)
        if uid in availability:
            actual_availability = availability[uid] is True
        elif handle is not None:
            actual_availability = True
        else:
            payload = embedded.get(uid) or {}
            actual_availability = payload.get("status") == "recorded" and bool(payload.get("parts"))
        if actual_availability != expected_availability:
            add("card_checkbox_library_availability_mismatch", entry, uid, {"card": actual_availability, "library": expected_availability})
        else:
            availability_matches += 1
        if uid in polarities and polarities[uid] != feature.get("polarity"):
            add("card_library_polarity_mismatch", entry, uid)
        if uid in statuses and statuses[uid] != feature.get("status"):
            add("card_library_status_mismatch", entry, uid)
        if canonical(embedded.get(uid)) != canonical(feature.get("spectral_fingerprint")):
            add("card_embedded_fingerprint_library_mismatch", entry, uid)
        else:
            embedded_fingerprint_matches += 1
        for part_index, part in enumerate((feature.get("spectral_fingerprint") or {}).get("parts") or []):
            curve_index = part.get("curve")
            if not isinstance(curve_index, int) or not 0 <= curve_index < len(spectra):
                add("fingerprint_curve_index_invalid", entry, uid, part_index)
                continue
            spectrum = spectra[curve_index]
            x, y = spectrum.get("x") or [], spectrum.get("y") or []
            li, ri = part.get("index_start"), part.get("index_end")
            if not isinstance(li, int) or not isinstance(ri, int) or not 0 <= li <= ri < len(x) or len(x) != len(y):
                add("fingerprint_sample_indices_invalid", entry, uid, part_index)
                continue
            expected_points = [[x[index], y[index]] for index in range(li, ri + 1)]
            if canonical(expected_points) != canonical(part.get("points") or []):
                add("fingerprint_points_card_samples_mismatch", entry, uid, part_index)
            else:
                card_sample_points_matches += 1
            if li != nearest(x, part["left"]) or ri != nearest(x, part["right"]):
                add("fingerprint_nearest_endpoint_indices_mismatch", entry, uid, part_index)
            else:
                nearest_index_matches += 1
            if part.get("point_count") != ri - li + 1:
                add("fingerprint_index_point_count_mismatch", entry, uid, part_index)
            if FM.canonical_sensor(part.get("sensor")) != FM.canonical_sensor(spectrum.get("sensor")):
                add("fingerprint_part_card_sensor_mismatch", entry, uid, part_index)
        if baseline.get("sample_sha256") != AC.sample_sha256(samples[entry]):
            add("card_review_baseline_sample_hash_stale", entry, uid)
        else:
            card_sample_hash_matches += 1
        current_review = (contexts[entry]["features"].get(uid) or {})
        baseline_review = (baseline.get("features") or {}).get(uid) or {}
        if baseline_review and baseline_review.get("verdict", "pending") != current_review.get("verdict", "pending"):
            add("card_review_baseline_verdict_stale", entry, uid)
        if handle is not None and feature.get("feature_type") != "ratio":
            parts = (feature.get("spectral_fingerprint") or {}).get("parts") or []
            if len(parts) == 1:
                handles_checked += 1
                part = parts[0]
                if not finite(handle.get("L")) or not finite(handle.get("R")) or abs(handle["L"] - part["left"]) > 1e-6 or abs(handle["R"] - part["right"]) > 1e-6:
                    add("handle_fingerprint_endpoint_mismatch", entry, uid)
                curve = handle.get("curve")
                if not isinstance(curve, int) or not 0 <= curve < len(spectra):
                    add("handle_curve_index_invalid", entry, uid)
                else:
                    spectrum = spectra[curve]
                    if FM.canonical_sensor(spectrum.get("sensor")) != FM.canonical_sensor(part.get("sensor")):
                        add("handle_fingerprint_sensor_mismatch", entry, uid)
                    if spectrum.get("record") != reference_map[key]["source_record"]["record"]:
                        add("handle_reference_record_mismatch", entry, uid)
        card_runtime_valid += 1

    official_cache = {}
    official_hash_matches = 0
    for key, evaluation in evaluation_map.items():
        if evaluation.get("execution_error"):
            add("calibration_execution_error", *key, detail=evaluation["execution_error"])
        if not evaluation.get("fingerprint_integrity", {}).get("all_recorded_and_hash_valid"):
            add("calibration_fingerprint_integrity_failure", *key)
        provenance = evaluation.get("official_provenance") or {}
        for kind in ("record", "axis"):
            relative = provenance.get(kind)
            expected_hash = provenance.get(f"{kind}_sha256")
            if not relative or not expected_hash:
                add("official_provenance_missing", *key, detail=kind)
                continue
            path = usgs_dir / relative
            if not path.is_file():
                add("official_provenance_file_missing", *key, detail=relative)
                continue
            if path not in official_cache:
                official_cache[path] = sha(path)
            if official_cache[path] != expected_hash:
                add("official_provenance_hash_mismatch", *key, detail=relative)
            else:
                official_hash_matches += 1
        replay = evaluation.get("exact_band_replay") or {}
        if replay.get("status") == "replayed" and not replay.get("within_diagnostic_numeric_tolerance"):
            add("exact_saved_band_numeric_mismatch", *key)
    error_count = sum(issue["severity"] == "error" for issue in issues)
    review_count = sum(issue["severity"] == "review" for issue in issues)
    issue_counts = dict(sorted(collections.Counter(issue["code"] for issue in issues).items()))
    result = {
        "schema": SCHEMA,
        "library_revision": library["version_control"]["revision"],
        "run_source": str(run_dir),
        "current_cards": len(samples),
        "current_features": len(features),
        "valid_references": len(references),
        "valid_semantic_propositions": sum(row["expert_semantic_validity"] == "valid_expert_semantics" for row in references),
        "checkbox_checked_current": len(checked),
        "explicit_checkbox_field_current": len(explicit),
        "default_checkbox_current": len(checked - explicit),
        "checkbox_checked_in_reference": len(checked_in_refs),
        "expected_checked_reference_count": len(expected),
        "card_runtime_rows_checked": card_runtime_valid,
        "card_availability_match_count": availability_matches,
        "embedded_fingerprint_match_count": embedded_fingerprint_matches,
        "card_sample_hash_match_count": card_sample_hash_matches,
        "single_part_handles_checked": handles_checked,
        "fingerprint_part_nearest_index_match_count": nearest_index_matches,
        "fingerprint_part_card_sample_points_match_count": card_sample_points_matches,
        "nearest_endpoint_sample_offset_part_count": endpoint_offset_part_count,
        "max_endpoint_sample_offset_um": max_endpoint_sample_offset,
        "endpoint_protocol": "declared endpoints plus nearest sampled channels; first/last points need not equal declared endpoints",
        "official_record_axis_hash_match_count": official_hash_matches,
        "issue_counts": issue_counts,
        "error_count": error_count,
        "review_count": review_count,
        "completeness_pass": not any(issue["code"] in {
            "checked_fingerprint_missing_from_valid_reference", "expected_valid_reference_missing",
            "unexpected_valid_reference_present", "current_card_missing", "geometry_row_missing",
            "duplicate_valid_reference_identity", "noncurrent_valid_reference_identity",
            "reference_evaluation_identity_order_mismatch",
        } for issue in issues),
        "consistency_pass": error_count == 0,
        "algorithmic_replay_limitations": summary["algorithmic_replay_unresolved_count"],
        "algorithmic_replay_limits_are_not_validity_errors": True,
        "derived_single_record_mappings": summary["record_mapping_basis_counts"].get("single_card_record_from_saved_fingerprint_curve_0", 0),
        "source_sentences_modified": False,
        "main_library_modified": False,
        "writeback_performed": False,
    }
    return {"summary": result, "issues": issues}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--cards-dir", type=Path, default=ROOT / "sample_parse_cards_20261022" / "sample_parse_cards")
    parser.add_argument("--ledger", type=Path, default=ROOT / "parse_review_ledger.csv")
    parser.add_argument("--run-dir", type=Path, default=ROOT / "reports" / "checked_geometry_r1160")
    parser.add_argument("--usgs-dir", type=Path, default=ROOT / "usgs_splib07")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.library, args.cards_dir, args.ledger, args.run_dir, args.usgs_dir)
    args.out.mkdir(parents=True, exist_ok=False)
    for name, value in result.items():
        (args.out / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
