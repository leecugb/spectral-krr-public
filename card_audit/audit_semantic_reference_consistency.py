#!/usr/bin/env python3
"""Deterministic read-only semantic and UID-relation consistency audit."""
import argparse
import collections
import html
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import spectral_semantics as SS

SCHEMA = "valid-expert-semantic-consistency-audit/1.0"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def plain(fragment):
    return html.unescape(re.sub(r"<[^>]+>", "", fragment))


def card_texts(cards_dir):
    output = {}
    for path in cards_dir.glob("*.html"):
        text = path.read_text(encoding="utf-8")
        match = re.search(r'data-sample="([^"]+)"', text)
        if match:
            output[html.unescape(match.group(1))] = text
    return output


def field_text(row, class_name):
    match = re.search(r'<span class="' + re.escape(class_name) + r'"[^>]*>(.*?)</span>', row, re.S)
    return plain(match.group(1)) if match else None


def audit(library_path, references_path, cards_dir):
    library = json.loads(library_path.read_text(encoding="utf-8"))
    references = json.loads(references_path.read_text(encoding="utf-8"))
    samples = {sample["entry"]: sample for sample in library["samples"]}
    features = {(sample["entry"], feature["uid"]): feature for sample in library["samples"] for feature in sample.get("features") or []}
    cards = card_texts(cards_dir)
    issues = []
    counts = collections.Counter()

    def add(code, entry, uid, detail=None, severity="error"):
        issues.append({"severity": severity, "code": code, "entry": entry, "uid": uid, "detail": detail})
        counts[code] += 1

    for reference in references:
        entry, uid = reference["identity"]["entry"], reference["identity"]["uid"]
        key = (entry, uid)
        if key not in features:
            add("semantic_reference_not_current", entry, uid)
            continue
        sample, feature = samples[entry], features[key]
        expected = SS.build_packet(sample, feature)
        actual = reference["source_proposition"]
        for field in ("type", "feature_type", "value_kind", "role", "polarity", "target", "modifiers", "sentence_ids", "source_sentences", "expert_text_immutable"):
            if canonical(actual.get(field)) != canonical(expected["source_proposition"].get(field)):
                add("source_proposition_field_mismatch", entry, uid, field)
        expected_attributions = feature.get("attributions") or []
        labels = [item.get("label") for item in actual.get("attribution_candidates") or []]
        if labels != expected_attributions:
            add("attribution_labels_changed", entry, uid)
        if len(labels) != len(set(labels)):
            add("duplicate_attribution_labels", entry, uid)
        for candidate in actual.get("attribution_candidates") or []:
            if candidate.get("state") != "expert_adjudicated_semantic_candidate_not_independently_verified" or candidate.get("expert_semantic_validity") != "valid_expert_semantics" or candidate.get("unique_H_confirmed") is not False:
                add("attribution_semantic_boundary_invalid", entry, uid)
        if actual.get("expert_semantic_validity") != "valid_expert_semantics" or actual.get("semantic_validity_unresolved"):
            add("source_semantic_validity_flag_missing", entry, uid)
        if reference.get("expert_semantic_validity") != "valid_expert_semantics" or reference.get("semantic_validity_unresolved"):
            add("reference_semantic_validity_flag_missing", entry, uid)
        modifiers = actual.get("modifiers") or []
        if any(not isinstance(value, str) or not value.strip() for value in modifiers) or len(modifiers) != len(set(modifiers)):
            add("modifier_list_malformed", entry, uid)
        sentence_ids = feature.get("sentence_ids") or []
        sentences = {sentence["id"]: sentence["text"] for sentence in sample.get("sentences") or []}
        if sentence_ids:
            if not reference.get("resolved_sentence_anchor"):
                add("resolved_anchor_marked_unresolved", entry, uid)
            for sid in sentence_ids:
                if sid not in sentences or not isinstance(sentences[sid], str) or not sentences[sid].strip():
                    add("source_sentence_unresolved_or_empty", entry, uid, sid)
                source_row = next((row for row in actual.get("source_sentences") or [] if row.get("id") == sid), None)
                if not source_row or source_row.get("text") != sentences.get(sid):
                    add("source_sentence_text_changed", entry, uid, sid)
        else:
            if reference.get("resolved_sentence_anchor"):
                add("unanchored_semantics_marked_anchored", entry, uid)
            if not feature.get("semantic") or not isinstance(feature.get("semantic"), str) or not feature["semantic"].strip():
                add("feature_level_semantic_text_missing", entry, uid)
            if reference.get("semantic_text_source") != "feature_level_expert_semantic":
                add("feature_level_semantic_source_mislabeled", entry, uid)
        if feature.get("feature_type") in {"band", "peak", "edge", "transmission_edge", "inflection"} and not finite(feature.get("wavelength")):
            add("absolute_target_missing_for_typed_feature", entry, uid)
        interval = feature.get("interval")
        if interval is not None and (not isinstance(interval, list) or len(interval) != 2 or not all(finite(value) for value in interval) or not interval[0] < interval[1]):
            add("semantic_interval_malformed", entry, uid, interval)
        current_uids = {item["uid"] for item in sample.get("features") or []}
        parent = feature.get("parent_uid")
        if parent is not None and (parent not in current_uids or parent == uid):
            add("parent_uid_invalid", entry, uid, parent)
        components = feature.get("component_uids") or []
        if len(components) != len(set(components)) or any(component not in current_uids or component == uid for component in components):
            add("component_uids_invalid", entry, uid, components)
        roles = feature.get("component_roles") or {}
        if components and roles and set(roles) != set(components):
            add("component_roles_incomplete", entry, uid, {"components": components, "roles": roles})
        elif components and not roles:
            add("component_roles_not_declared", entry, uid, {"components": components, "roles": roles}, severity="review")
        relation = reference.get("structure_relation") or {}
        for field, expected_value in (
            ("parent_uid", parent), ("component_uids", components),
            ("component_roles", roles), ("relation", feature.get("relation")),
            ("truncation_relation", feature.get("truncation_relation")),
            ("shape_notes", feature.get("shape_notes") or []),
        ):
            if canonical(relation.get(field)) != canonical(expected_value):
                add("structure_relation_field_changed", entry, uid, field)
        declared = bool(parent or components or feature.get("relation") or feature.get("truncation_relation"))
        if declared and relation.get("state") != "expert_adjudicated_valid_structure_semantics":
            add("declared_structure_not_marked_valid", entry, uid)
        if not declared and relation.get("state") != "not_declared":
            add("undeclared_structure_state_invalid", entry, uid)
        if relation.get("expert_semantic_validity") != "valid_expert_semantics" or relation.get("semantic_validity_unresolved"):
            add("structure_semantic_validity_missing", entry, uid)
        for part in (feature.get("spectral_fingerprint") or {}).get("parts") or []:
            source_uid = part.get("source_uid")
            if source_uid is not None and (source_uid not in current_uids or source_uid == uid):
                add("fingerprint_source_uid_invalid", entry, uid, source_uid)
        for field in ("truncated_by_uid", "shoulder_uid", "masked_by_uid", "masker_uid", "component_uid"):
            value = feature.get(field)
            if value is not None and (value not in current_uids or value == uid):
                add("masking_relation_uid_invalid", entry, uid, {field: value})
        for relation_field in ("masking", "truncation_relation"):
            payload = feature.get(relation_field) or {}
            if isinstance(payload, dict):
                for relation_uid, value in payload.items():
                    if relation_uid.endswith("_uid") and value is not None and value not in current_uids:
                        add("nested_relation_uid_invalid", entry, uid, {relation_uid: value})
        if feature.get("feature_type") == "ratio":
            part_roles = [part.get("role") for part in (feature.get("spectral_fingerprint") or {}).get("parts") or []]
            if part_roles != ["depth_a", "depth_b"]:
                add("ratio_depth_roles_invalid", entry, uid, part_roles)
        if entry not in cards:
            add("semantic_card_missing", entry, uid)
        else:
            row_match = re.search(r'<tr data-fk="' + re.escape(uid) + r'".*?</tr>', cards[entry], re.S)
            if not row_match:
                add("semantic_card_row_missing", entry, uid)
            else:
                row = row_match.group(0)
                visible_semantic = field_text(row, "semantic-text")
                visible_suffix = field_text(row, "semantic-attribution")
                visible_computed = field_text(row, "computed-text")
                if not visible_semantic:
                    add("card_expert_semantic_missing", entry, uid)
                else:
                    counts["visible_semantic_fields_checked"] += 1
                    combined = visible_semantic + (visible_suffix.rstrip() if visible_suffix else "")
                    if combined != (feature.get("semantic") or ""):
                        add("card_visible_semantic_mismatch", entry, uid)
                    if visible_suffix is not None:
                        expected_suffix = " [attribution: " + "|".join(feature.get("attributions") or []) + "]"
                        if visible_suffix.strip() != expected_suffix.strip():
                            add("card_visible_attribution_suffix_mismatch", entry, uid)
                if visible_computed is not None:
                    counts["visible_computed_fields_checked"] += 1
                    if (
                        feature.get("status") == "excluded_sample"
                        and visible_computed == "sample excluded by spectral quality rules"
                        and feature.get("computed_semantic") is None
                    ):
                        counts["excluded_sample_computed_placeholder_count"] += 1
                    elif visible_computed != (feature.get("computed_semantic") or ""):
                        add("card_visible_computed_semantic_mismatch", entry, uid)

    # Parent links must be acyclic within each current card.
    for sample in library["samples"]:
        entry = sample["entry"]
        parent_graph = {feature["uid"]: feature.get("parent_uid") for feature in sample.get("features") or [] if feature.get("parent_uid")}
        for uid in parent_graph:
            seen, current = set(), uid
            while current in parent_graph:
                if current in seen:
                    add("parent_uid_cycle", entry, uid, current)
                    break
                seen.add(current)
                current = parent_graph[current]
    errors = sum(issue["severity"] == "error" for issue in issues)
    reviews = sum(issue["severity"] == "review" for issue in issues)
    summary = {
        "schema": SCHEMA,
        "library_revision": library["version_control"]["revision"],
        "valid_references": len(references),
        "source_propositions_checked": len(references),
        "sentence_anchored_references": sum(bool((features[(row["identity"]["entry"], row["identity"]["uid"])]).get("sentence_ids")) for row in references),
        "feature_level_text_references": sum(not (features[(row["identity"]["entry"], row["identity"]["uid"])]).get("sentence_ids") for row in references),
        "visible_semantic_fields_checked": counts["visible_semantic_fields_checked"],
        "visible_computed_fields_checked": counts["visible_computed_fields_checked"],
        "excluded_sample_computed_placeholder_count": counts["excluded_sample_computed_placeholder_count"],
        "excluded_sample_placeholder_is_semantic_mismatch": False,
        "issue_counts": {key: value for key, value in sorted(counts.items()) if not key.startswith("visible_") and key != "excluded_sample_computed_placeholder_count"},
        "error_count": errors,
        "review_count": reviews,
        "component_roles_not_declared_count": counts["component_roles_not_declared"],
        "component_role_labels_optional_for_valid_composite_semantics": True,
        "semantic_completeness_pass": not any(issue["code"] in {"semantic_reference_not_current", "source_sentence_unresolved_or_empty", "feature_level_semantic_text_missing", "source_semantic_validity_flag_missing", "reference_semantic_validity_flag_missing"} for issue in issues),
        "semantic_consistency_pass": errors == 0,
        "main_library_modified": False,
        "source_sentences_modified": False,
        "writeback_performed": False,
    }
    return {"summary": summary, "issues": issues}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--references", type=Path, default=ROOT / "reports" / "checked_geometry_r1160" / "calibration_references.json")
    parser.add_argument("--cards-dir", type=Path, default=ROOT / "sample_parse_cards_20261022" / "sample_parse_cards")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.library, args.references, args.cards_dir)
    args.out.mkdir(parents=True, exist_ok=True)
    for name, value in result.items():
        (args.out / f"semantic_{name}.json").write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
