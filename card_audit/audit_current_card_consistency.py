#!/usr/bin/env python3
"""Read-only consistency audit anchored on current structured card information."""
import argparse
import collections
import html
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from normalize_feature_semantic_tables import CELL_RE, visible_rows


def variable(text, name, default=None):
    marker = "var " + name + " = "
    start = text.find(marker)
    if start < 0:
        return default
    value, _ = json.JSONDecoder().raw_decode(text[start + len(marker):])
    return value


def normalized(value):
    return " ".join(str(value).split())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.out.exists():
        raise ValueError("output already exists; use a new audit directory")
    library = json.loads((root / "sample_parse_library.json").read_text(encoding="utf-8"))
    band = json.loads((root / "band_kb.json").read_text(encoding="utf-8"))
    semantic = json.loads((root / "semantic_feature_table.json").read_text(encoding="utf-8"))
    samples = {sample["entry"]: sample for sample in library["samples"]}
    semantic_map = {(feature["entry"], feature.get("uid")): feature for feature in semantic["entries"]}
    band_map = {(feature["entry"], feature.get("uid")): feature for feature in band["expert_entries"]}
    with (root / "semantic_feature_table.csv").open(encoding="utf-8-sig", newline="") as stream:
        csv_rows = list(__import__("csv").DictReader(stream))
    with (root / "parse_review_ledger.csv").open(encoding="utf-8-sig", newline="") as stream:
        ledger_rows = list(__import__("csv").DictReader(stream))
    csv_map = collections.defaultdict(list)
    ledger_map = collections.defaultdict(list)
    for row in csv_rows:
        csv_map[(row["entry"], row.get("uid"))].append(row)
    for row in ledger_rows:
        ledger_map[(row["entry"], row.get("uid"))].append(row)
    issues = []
    counts = collections.Counter()

    def issue(kind, entry, uid=None, detail=None, **extra):
        counts[kind] += 1
        row = {"kind": kind, "entry": entry, "uid": uid}
        if detail is not None:
            row["detail"] = detail
        row.update(extra)
        issues.append(row)

    fields = (
        "wavelength", "feature_type", "value_kind", "role", "polarity", "interval",
        "attributions", "attribution_modes", "origin_classes", "clark_origin_classes",
        "sentence_ids", "mention_ids", "semantic", "computed_semantic", "status", "reason",
        "vector", "source", "parent_uid", "component_uids", "component_roles",
        "component_role", "component_evidence", "relation", "shape_notes",
        "truncated_by_uid", "related_feature_uid", "comparison_targets",
        "diagnostic_cautions", "independent_scalar_approved", "fingerprint_available",
        "spectral_fingerprint", "geometry_profile", "truncation_relation",
        "slope_break_relation", "slope_break_vector",
    )
    structural = {
        "parent_uid", "component_uids", "component_roles", "component_role",
        "component_evidence", "relation", "truncated_by_uid", "related_feature_uid",
        "independent_scalar_approved", "truncation_relation", "slope_break_relation",
    }

    for sample in library["samples"]:
        entry = sample["entry"]
        for feature in sample.get("features") or []:
            uid = feature["uid"]
            key = (entry, uid)
            for mirror_name, mapping in (("semantic", semantic_map), ("band", band_map)):
                mirror = mapping.get(key)
                if mirror is None:
                    issue("mirror_identity_missing", entry, uid, mirror=mirror_name)
                    continue
                for field in fields:
                    if field in mirror and mirror[field] != feature.get(field):
                        issue("mirror_value_mismatch", entry, uid, mirror=mirror_name, field=field,
                              card_value=feature.get(field), mirror_value=mirror[field])
                    elif field in structural and feature.get(field) is not None and field not in mirror:
                        issue("mirror_structural_field_missing", entry, uid, mirror=mirror_name, field=field)
            for table_name, mapping in (("semantic_csv", csv_map), ("ledger", ledger_map)):
                matches = mapping.get(key, [])
                if len(matches) != 1:
                    issue("table_identity_error", entry, uid, table=table_name, matches=len(matches))
                    continue
                row = matches[0]
                expected = {
                    "status": feature.get("status") or "",
                    "reason": feature.get("reason") or "",
                    "feature_type": feature.get("feature_type") or "",
                    "wavelength": "" if feature.get("wavelength") is None else str(feature["wavelength"]),
                    "role": feature.get("role") or "",
                }
                semantic_field = "expert_semantic" if table_name == "ledger" else "semantic"
                expected[semantic_field] = feature.get("semantic") or ""
                if table_name == "ledger" or "computed_semantic" in row:
                    expected["computed_semantic"] = feature.get("computed_semantic") or ""
                for field, value in expected.items():
                    if field in row and row[field] != value:
                        issue("table_value_mismatch", entry, uid, table=table_name, field=field,
                              card_value=value, table_value=row[field])

    cards_dir = root / "sample_parse_cards_20261022" / "sample_parse_cards"
    cards = sorted(cards_dir.glob("[0-9][0-9][0-9]_*.html"))
    card_entries = set()
    for path in cards:
        text = path.read_text(encoding="utf-8")
        match = re.search(r'<body data-sample="([^"]+)"', text)
        if not match:
            issue("card_identity_missing", path.name)
            continue
        entry = html.unescape(match.group(1))
        if entry not in samples:
            issue("card_entry_not_in_library", entry, card=path.name)
            continue
        if entry in card_entries:
            issue("duplicate_card_entry", entry, card=path.name)
        card_entries.add(entry)
        features = {feature["uid"]: feature for feature in samples[entry].get("features") or []}
        statuses = variable(text, "FEATURE_STATUSES", {})
        polarities = variable(text, "FEATURE_POLARITIES", {})
        handles = variable(text, "HANDLES", {})
        components = variable(text, "FEATURE_COMPONENTS", {})
        availability = variable(text, "FINGERPRINT_AVAILABILITY", None)
        if set(statuses) != set(features):
            issue("card_status_uid_coverage", entry, detail={"library": sorted(features), "card": sorted(statuses)}, card=path.name)
        if set(polarities) != set(features):
            issue("card_polarity_uid_coverage", entry, card=path.name)
        for uid, feature in features.items():
            if statuses.get(uid) != feature.get("status"):
                issue("card_status_mismatch", entry, uid, card_value=statuses.get(uid), library_value=feature.get("status"), card=path.name)
            if polarities.get(uid) != feature.get("polarity"):
                issue("card_polarity_mismatch", entry, uid, card=path.name)
            if uid in handles and handles[uid].get("status") != feature.get("status"):
                issue("handle_status_mismatch", entry, uid, card_value=handles[uid].get("status"), library_value=feature.get("status"), card=path.name)
            expected_available = feature.get("fingerprint_available")
            if availability is not None and expected_available is not None and availability.get(uid) != expected_available:
                issue("card_availability_mismatch", entry, uid, card=path.name)
            expected_components = {
                "component_uids": feature.get("component_uids") or [],
                "component_roles": feature.get("component_roles") or {},
                "relation": feature.get("relation"),
            }
            card_components = components.get(uid)
            if feature.get("component_uids"):
                if not isinstance(card_components, dict):
                    issue("card_component_missing", entry, uid, card=path.name)
                else:
                    for field, value in expected_components.items():
                        if card_components.get(field) != value:
                            issue("card_component_mismatch", entry, uid, field=field,
                                  library_value=value, card_value=card_components.get(field), card=path.name)
            elif card_components and card_components.get("component_uids"):
                issue("card_component_unexpected", entry, uid, card=path.name)
        card_fingerprints = {}
        for match in re.finditer(r'<pre class="fingerprint-json" data-uid="([^"]+)">(.*?)</pre>', text, re.S):
            uid = match.group(1)
            try:
                card_fingerprints[uid] = json.loads(html.unescape(match.group(2)))
            except json.JSONDecodeError as error:
                issue("card_fingerprint_json_invalid", entry, uid, detail=str(error), card=path.name)
        for uid, fingerprint in card_fingerprints.items():
            if uid not in features:
                issue("card_fingerprint_unexpected", entry, uid, card=path.name)
            elif fingerprint != features[uid].get("spectral_fingerprint"):
                issue("card_fingerprint_mismatch", entry, uid, card=path.name)
        for uid, feature in features.items():
            if feature.get("spectral_fingerprint") is not None and uid not in card_fingerprints:
                issue("card_fingerprint_missing", entry, uid, card=path.name)
        rows = {row["uid"]: row["cells"] for row in visible_rows(text)}
        if set(rows) != set(features):
            issue("card_semantic_row_coverage", entry,
                  detail={"library": sorted(features), "card": sorted(rows)}, card=path.name)
        for uid, cells in rows.items():
            if uid not in features or len(cells) < 8:
                continue
            feature = features[uid]
            match = re.search(r'<tr data-fk="' + re.escape(uid) + r'"[^>]*>.*?</tr>', text, re.S)
            raw_cells = list(CELL_RE.finditer(match.group(0)))
            badge_match = re.search(r'<span class="semantic-badges">(.*)</span>', raw_cells[4].group(1), re.S)
            badges = badge_match.group(1) if badge_match else ""
            expected_semantic = normalized(feature.get("semantic", "") + " " + re.sub(r"<[^>]+>", "", badges))
            if normalized(cells[4]) != expected_semantic:
                issue("card_semantic_text_mismatch", entry, uid, card=path.name)
            card_computed = normalized(cells[5])
            library_computed = normalized(feature.get("computed_semantic") or "")
            presentation_placeholder = (
                not library_computed
                and (
                    (feature.get("status") == "no_spectrum_coverage" and card_computed == "no_spectrum_coverage")
                    or (feature.get("status") == "excluded_sample" and card_computed == "sample excluded by spectral quality rules")
                )
            )
            if not presentation_placeholder and card_computed != library_computed:
                issue("card_computed_semantic_mismatch", entry, uid, card=path.name)
            if not normalized(cells[7]).startswith(str(feature.get("status"))):
                issue("card_visible_status_mismatch", entry, uid, card=path.name)

    for entry in sorted(set(samples) - card_entries):
        issue("library_card_missing", entry)
    report = {
        "schema": "current-card-semantic-consistency-audit/1.0",
        "authority": "current structured card records; historical snapshots excluded",
        "library_revision": library["version_control"]["revision"],
        "cards": len(cards), "library_samples": len(samples),
        "features": sum(len(sample.get("features") or []) for sample in library["samples"]),
        "issue_counts": dict(sorted(counts.items())),
        "issues": issues,
        "historical_outputs_in_scope": False,
        "frozen_skill_snapshots_in_scope": False,
        "source_sentences_modified": False,
        "automatic_writeback": False,
    }
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"cards": len(cards), "features": report["features"], "issue_counts": report["issue_counts"], "issues": len(issues)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
