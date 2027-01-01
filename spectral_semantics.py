#!/usr/bin/env python3
"""Four-layer, read-only semantic projection for the spectral fingerprint library.

Layers are source proposition, measured observation, evidence relation and
adjudication state. Existing expert/computed prose is preserved verbatim. The
projection never rewrites the main library, never treats B as proof of H, and
never converts unresolved geometry into a negative measurement.
"""
import argparse
import collections
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import fingerprint_knowledge_graph as FKG
import clay_ir_reasoning as CIR

SCHEMA = "spectral-semantic-packet/1.0"
TYPE_MAP = {
    "band": "band_observation",
    "ratio": "band_depth_ratio",
    "feature_region": "region_observation",
    "peak": "peak_observation",
    "edge": "edge_observation",
    "transmission_edge": "edge_observation",
    "inflection": "edge_observation",
    "upturn": "trend_observation",
    "downturn": "trend_observation",
    "flat_region": "trend_observation",
    "saturation": "trend_observation",
    "reflectance_feature": "trend_observation",
    "fingerprint": "fingerprint_observation",
    "fingerprint_match": "fingerprint_observation",
}
TENTATIVE = re.compile(r"\b(?:could|possibly|possibility|may|might|probably|uncertain)\b", re.I)
SUGGESTIVE = re.compile(r"\bsuggest", re.I)


def _id(prefix, *parts):
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True)
    return f"{prefix}_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]}"


def _modality(text):
    if TENTATIVE.search(text or ""):
        return "tentative"
    if SUGGESTIVE.search(text or ""):
        return "suggestive"
    return "assertive"


def _fingerprint_parts(feature):
    fingerprint = feature.get("spectral_fingerprint") or {}
    return [
        {
            "role": part.get("role"),
            "source_uid": part.get("source_uid"),
            "curve": part.get("curve"),
            "sensor": part.get("sensor"),
            "left": part.get("left"),
            "right": part.get("right"),
            "index_start": part.get("index_start"),
            "index_end": part.get("index_end"),
            "point_count": part.get("point_count"),
            "sha256": part.get("sha256"),
        }
        for part in fingerprint.get("parts") or []
    ]


def _relation(feature, parts):
    status = feature.get("status")
    polarity = feature.get("polarity")
    kind = TYPE_MAP.get(feature.get("feature_type"), "untyped_observation")
    if polarity == "absent":
        state = "absence_claim_not_evaluated_by_current_projection"
    elif status == "no_spectrum_coverage":
        state = "not_evaluable_no_spectrum_coverage"
    elif status == "excluded_sample":
        state = "excluded_from_observation"
    elif status == "geometry_unresolved":
        state = "B_unresolved_geometry"
    elif status == "composite_member_resolved":
        state = (
            "B_parent_shared_geometry_available_for_review"
            if feature.get("parent_uid")
            else "B_unresolved_parent_link_missing"
        )
    elif kind == "band_depth_ratio" and {part["role"] for part in parts} != {"depth_a", "depth_b"}:
        state = "B_unresolved_ratio_components_incomplete"
    elif status == "ok" and parts:
        state = "B_observation_available_for_review"
    elif status == "ok":
        state = "B_geometry_available_but_fingerprint_incomplete"
    else:
        state = "B_requires_review"
    return {
        "state": state,
        "H_state": "not_independently_evaluated",
        "B_does_not_imply_unique_H": True,
        "unresolved_is_not_negative": True,
    }


def _finite_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _validation(sample, feature, parts):
    issues = []
    kind = TYPE_MAP.get(feature.get("feature_type"), "untyped_observation")
    if not feature.get("sentence_ids"):
        issues.append({
            "severity": "warning",
            "code": "source_sentence_anchor_absent",
            "detail": "Feature may be manually added; do not infer that adjudication is incomplete.",
        })
    if kind == "untyped_observation":
        issues.append({"severity": "error", "code": "unknown_feature_type", "detail": feature.get("feature_type")})
    if kind == "band_observation" and not _finite_number(feature.get("wavelength")):
        issues.append({"severity": "error", "code": "band_target_missing", "detail": feature.get("wavelength")})
    if kind == "band_depth_ratio":
        roles = {part["role"] for part in parts}
        if roles != {"depth_a", "depth_b"}:
            issues.append({"severity": "error", "code": "ratio_components_incomplete", "detail": sorted(roles)})
        if not feature.get("interval") or len(feature["interval"]) != 2:
            issues.append({"severity": "error", "code": "ratio_interval_invalid", "detail": feature.get("interval")})
    if kind == "region_observation" and feature.get("value_kind") == "range_interval":
        interval = feature.get("interval")
        if not isinstance(interval, list) or len(interval) != 2:
            issues.append({"severity": "error", "code": "region_interval_invalid", "detail": interval})
    fingerprint = feature.get("spectral_fingerprint") or {}
    if fingerprint.get("status") == "recorded" and not parts:
        issues.append({"severity": "warning", "code": "recorded_fingerprint_has_no_parts", "detail": fingerprint.get("reason")})
    if feature.get("status") == "composite_member_resolved" and not feature.get("parent_uid"):
        issues.append({"severity": "error", "code": "composite_parent_missing", "detail": "parent_uid is required for parent-shared resolved geometry"})
    if feature.get("geometry_profile") == "fingerprint_truncated_CR_shoulder_morphology_v1" and not feature.get("truncation_relation"):
        issues.append({"severity": "error", "code": "truncation_relation_missing", "detail": "truncated shoulder requires parent_uid, truncated_by_uid and shoulder_uid"})
    if feature.get("status") == "ok" and not feature.get("computed_semantic"):
        issues.append({"severity": "warning", "code": "computed_semantics_missing", "detail": "status is ok"})
    if len(feature.get("sentence_ids") or []) > 1:
        issues.append({"severity": "info", "code": "multi_sentence_scope", "detail": feature["sentence_ids"]})
    return issues


def _target(feature):
    value_kind = feature.get("value_kind")
    target = {
        "wavelength": feature.get("wavelength"),
        "interval": feature.get("interval"),
        "value_kind": value_kind,
    }
    if value_kind == "range_lower_bounded":
        target["bounds"] = {"lower": feature.get("wavelength"), "upper": None, "open_upper": True}
    elif value_kind == "range_upper_bounded":
        target["bounds"] = {"lower": None, "upper": feature.get("wavelength"), "open_lower": True}
    elif value_kind == "qualitative_region":
        target["bounds"] = {"lower": None, "upper": None, "qualitative": True}
    return target


def _structure_relation(feature):
    """Preserve explicit parent/component relations without executing prose."""
    components = list(feature.get("component_uids") or [])
    roles = dict(feature.get("component_roles") or {})
    declared = bool(feature.get("parent_uid") or components or feature.get("relation") or feature.get("truncation_relation"))
    return {
        "parent_uid": feature.get("parent_uid"),
        "component_uids": components,
        "component_roles": roles,
        "relation": feature.get("relation"),
        "truncation_relation": feature.get("truncation_relation"),
        "shape_notes": list(feature.get("shape_notes") or []),
        "state": "declared_relation_available_for_contract_review" if declared else "not_declared",
        "component_roles_fully_typed": bool(components) and set(components) == set(roles),
        "source_positions_are_target_measurements": False,
        "missing_relation_is_physical_absence": False,
        "writeback_eligible": False,
    }


def build_packet(sample, feature, adjudication_context=None):
    """Project one existing feature without changing its scientific meaning."""
    kind = TYPE_MAP.get(feature.get("feature_type"), "untyped_observation")
    parts = _fingerprint_parts(feature)
    sentences = {sentence["id"]: sentence["text"] for sentence in sample.get("sentences") or []}
    sentence_ids = feature.get("sentence_ids") or []
    source_sentences = [
        {"id": sid, "text": sentences.get(sid), "modality": _modality(sentences.get(sid))}
        if sid in sentences else {"id": sid, "text": None, "modality": "unresolved_anchor"}
        for sid in sentence_ids
    ]
    source = feature.get("source") or {}
    vector = feature.get("vector") or {}
    observation_identity = {
        "record": source.get("record"),
        "sensor": source.get("sensor"),
        "measurement": source.get("measurement"),
        "vector": vector,
        "fingerprint_sha256": [part["sha256"] for part in parts],
    }
    packet = {
        "schema": SCHEMA,
        "identity": {
            "entry": sample["entry"],
            "uid": feature["uid"],
            "proposition_id": _id("prop", sample["entry"], feature["uid"]),
            "observation_id": _id("obs", observation_identity),
            "identity_rule": "proposition uses (entry,uid); observation changes with record, geometry or fingerprint",
        },
        "source_proposition": {
            "type": kind,
            "feature_type": feature.get("feature_type"),
            "value_kind": feature.get("value_kind"),
            "role": feature.get("role"),
            "polarity": feature.get("polarity"),
            "target": _target(feature),
            "modifiers": feature.get("modifiers") or [],
            "attribution_candidates": [
                {"label": value, "state": "source_claim_only_not_verified"}
                for value in feature.get("attributions") or []
            ],
            "sentence_ids": sentence_ids,
            "source_sentences": source_sentences,
            "expert_text_immutable": feature.get("semantic"),
        },
        "measured_observation": {
            "status": feature.get("status"),
            "reason": feature.get("reason"),
            "computed_text": feature.get("computed_semantic"),
            "geometry_profile": feature.get("geometry_profile"),
            "source": source,
            "vector": vector,
            "fingerprint_status": (feature.get("spectral_fingerprint") or {}).get("status"),
            "fingerprint_available": feature.get("fingerprint_available"),
            "fingerprint_parts": parts,
        },
        "source_knowledge": FKG.feature_context(sample, feature),
        "clay_ir_context": CIR.feature_context(sample, feature),
        "structure_relation": _structure_relation(feature),
        "evidence_relation": _relation(feature, parts),
        "adjudication": {
            "current_library_status": feature.get("status"),
            "diagnostic_cautions": feature.get("diagnostic_cautions") or [],
            "expert_semantics_preserved": True,
            "computed_update_overwrites_source": False,
            "sample_review": (adjudication_context or {}).get("sample") or {"recorded": False},
            "feature_review": ((adjudication_context or {}).get("features") or {}).get(feature["uid"]) or {
                "verdict": "pending", "rationale": "", "recorded": False,
            },
            "source_change_id": (adjudication_context or {}).get("source_change_id"),
            "source_export_revision": (adjudication_context or {}).get("source_export_revision"),
            "verdict_support_weight": None,
            "verdict_is_evidence_weight": False,
            "rationale_is_executable_rule": False,
            "missing_review_is_negative_evidence": False,
            "writeback_eligible": False,
        },
        "validation": _validation(sample, feature, parts),
    }
    return packet


def build_edges(packet):
    """Create explicit semantic graph edges while preserving all qualifiers."""
    identity = packet["identity"]
    prop = identity["proposition_id"]
    obs = identity["observation_id"]
    edges = []
    for sid in packet["source_proposition"]["sentence_ids"]:
        edges.append({"from": prop, "type": "anchored_in_source_sentence", "to": f"{identity['entry']}:{sid}"})
    edges.append({"from": prop, "type": "has_measured_observation", "to": obs})
    for part in packet["measured_observation"]["fingerprint_parts"]:
        edges.append({
            "from": obs,
            "type": "has_fingerprint_component",
            "to": part["sha256"],
            "role": part["role"],
            "source_uid": part["source_uid"],
        })
    for attribution in packet["source_proposition"]["attribution_candidates"]:
        edges.append({
            "from": prop,
            "type": "has_unverified_H_candidate",
            "to": attribution["label"],
            "state": attribution["state"],
        })
    knowledge = packet.get("source_knowledge") or {}
    mineral = knowledge.get("source_mineral") or {}
    for mineral_id in mineral.get("ids") or ([] if not mineral.get("id") else [mineral["id"]]):
        edges.append({
            "from": prop,
            "type": "has_source_mineral_context",
            "to": f"source_mineral:{mineral_id}",
            "membership_scope": mineral.get(
                "membership_scope", "card_level_source_context_not_feature_specific_attribution"
            ),
            "target_attribution_allowed": False,
        })
    for membership in knowledge.get("mechanism_memberships") or []:
        edges.append({
            "from": prop,
            "type": "has_expert_mechanism_model_context",
            "to": f"mechanism_model:{membership['model_id']}",
            "state": membership["state"],
        })
    for link in knowledge.get("mechanism_links") or []:
        for source_uid in link.get("from") or []:
            for target_uid in link.get("to") or []:
                edges.append({
                    "from": f"{identity['entry']}:{source_uid}",
                    "to": f"{identity['entry']}:{target_uid}",
                    "type": "expert_given_mechanism_link",
                    "relation_type": link.get("type"),
                    "basis": link.get("basis"),
                    "support_effect": link.get("support_effect"),
                    "independently_verified": False,
                })
    for candidate in (packet.get("clay_ir_context") or {}).get("candidate_contexts") or []:
        edges.append({
            "from": prop,
            "type": "has_literature_structural_semantic_candidate",
            "to": f"clay_ir:{candidate['feature_id']}",
            "assignment_status": candidate["assignment_status"],
            "source_printed_page": candidate["source_printed_page"],
            "support_effect": "source_context_only",
            "target_attribution_allowed": False,
        })
    for relation_id in (packet.get("clay_ir_context") or {}).get("relation_ids") or []:
        edges.append({
            "from": prop,
            "type": "has_literature_fundamental_overtone_combination_context",
            "to": f"clay_ir_relation:{relation_id}",
            "support_effect": "source_context_only",
            "target_attribution_allowed": False,
        })
    structure = packet.get("structure_relation") or {}
    if structure.get("parent_uid"):
        edges.append({
            "from": f"{identity['entry']}:{identity['uid']}",
            "to": f"{identity['entry']}:{structure['parent_uid']}",
            "type": "has_declared_parent",
            "state": "source_structure_candidate_not_independently_verified",
        })
    for component_uid in structure.get("component_uids") or []:
        edges.append({
            "from": f"{identity['entry']}:{identity['uid']}",
            "to": f"{identity['entry']}:{component_uid}",
            "type": "has_declared_component",
            "component_role": (structure.get("component_roles") or {}).get(component_uid),
            "state": "source_structure_candidate_not_independently_verified",
        })
    return edges


def build_projection(library, adjudication_by_entry=None):
    adjudication_by_entry = adjudication_by_entry or {}
    packets = [
        build_packet(sample, feature, adjudication_by_entry.get(sample["entry"]))
        for sample in library["samples"] for feature in sample.get("features") or []
    ]
    edges = [edge for packet in packets for edge in build_edges(packet)]
    review = []
    for packet in packets:
        for issue in packet["validation"]:
            if issue["severity"] == "info":
                continue
            review.append({
                "entry": packet["identity"]["entry"],
                "uid": packet["identity"]["uid"],
                "proposition_id": packet["identity"]["proposition_id"],
                "severity": issue["severity"],
                "code": issue["code"],
                "detail": issue["detail"],
            })
        if packet["evidence_relation"]["state"] == "B_geometry_available_but_fingerprint_incomplete":
            review.append({
                "entry": packet["identity"]["entry"],
                "uid": packet["identity"]["uid"],
                "proposition_id": packet["identity"]["proposition_id"],
                "severity": "review",
                "code": "fingerprint_incomplete_on_ok_feature",
                "detail": "Geometry is marked ok but complete fingerprint components are unavailable.",
            })
    types = collections.Counter(packet["source_proposition"]["type"] for packet in packets)
    polarity = collections.Counter(str(packet["source_proposition"]["polarity"]) for packet in packets)
    statuses = collections.Counter(str(packet["measured_observation"]["status"]) for packet in packets)
    relations = collections.Counter(packet["evidence_relation"]["state"] for packet in packets)
    issue_counts = collections.Counter(item["code"] for item in review)
    ratio = [packet for packet in packets if packet["source_proposition"]["type"] == "band_depth_ratio"]
    summary = {
        "schema": SCHEMA,
        "library_revision": library["version_control"]["revision"],
        "features": len(packets),
        "proposition_types": dict(sorted(types.items())),
        "polarity": dict(sorted(polarity.items())),
        "observation_status": dict(sorted(statuses.items())),
        "evidence_relations": dict(sorted(relations.items())),
        "source_anchored_features": sum(bool(packet["source_proposition"]["sentence_ids"]) for packet in packets),
        "features_with_H_candidates": sum(bool(packet["source_proposition"]["attribution_candidates"]) for packet in packets),
        "ratio_features": len(ratio),
        "ratio_with_two_fingerprint_components": sum(
            {part["role"] for part in packet["measured_observation"]["fingerprint_parts"]} == {"depth_a", "depth_b"}
            for packet in ratio
        ),
        "fingerprint_components": sum(len(packet["measured_observation"]["fingerprint_parts"]) for packet in packets),
        "semantic_edges": len(edges),
        "features_with_structure_relations": sum(
            packet["structure_relation"]["state"] != "not_declared" for packet in packets
        ),
        "features_with_recorded_adjudication": sum(
            bool(packet["adjudication"]["feature_review"].get("recorded")) for packet in packets
        ),
        "verdicts_change_support": False,
        "rationales_automatically_become_rules": False,
        "source_mineral_declared_features": sum(
            (packet.get("source_knowledge") or {}).get("source_mineral", {}).get("status") == "source_declared"
            for packet in packets
        ),
        "source_mineral_contexts": len({
            mineral_id
            for packet in packets
            for mineral_id in (
                (packet.get("source_knowledge") or {}).get("source_mineral", {}).get("ids")
                or (
                    [(packet.get("source_knowledge") or {}).get("source_mineral", {}).get("id")]
                    if (packet.get("source_knowledge") or {}).get("source_mineral", {}).get("id")
                    else []
                )
            )
        }),
        "multi_source_mineral_context_features": sum(
            (packet.get("source_knowledge") or {}).get("source_mineral", {}).get("multi_source_context", False)
            for packet in packets
        ),
        "source_mineral_context_scope": "card_level_not_feature_specific_attribution",
        "features_with_expert_mechanism_model": sum(
            bool((packet.get("source_knowledge") or {}).get("mechanism_memberships"))
            for packet in packets
        ),
        "source_mineral_inheritance_allowed": False,
        "clay_ir_context_available_features": sum(
            (packet.get("clay_ir_context") or {}).get("state") == "source_candidate_context_available"
            for packet in packets
        ),
        "clay_ir_candidate_links": sum(
            len((packet.get("clay_ir_context") or {}).get("candidate_contexts") or [])
            for packet in packets
        ),
        "clay_ir_qualified_relation_links": sum(
            len((packet.get("clay_ir_context") or {}).get("relation_ids") or [])
            for packet in packets
        ),
        "clay_ir_incomplete_relation_traces": sum(
            len((packet.get("clay_ir_context") or {}).get("relation_traces") or [])
            for packet in packets
        ),
        "clay_ir_calculated_not_detected_links": sum(
            len((packet.get("clay_ir_context") or {}).get("calculated_not_detected_contexts") or [])
            for packet in packets
        ),
        "clay_ir_support_effect": "source_context_only_not_positive_support",
        "review_issues": len(review),
        "review_issue_types": dict(sorted(issue_counts.items())),
        "writeback_eligible_objects": 0,
        "main_library_modified": False,
        "boundary": "Read-only semantic projection. H candidates and current evidence relations require human adjudication; unresolved does not mean absent.",
    }
    paradigm = {
        "schema": SCHEMA,
        "layers": [
            {"name": "source_proposition", "rule": "immutable expert meaning, typed target, polarity, modality and H candidates"},
            {"name": "measured_observation", "rule": "computed geometry and fingerprint, versioned independently of proposition identity"},
            {"name": "evidence_relation", "rule": "B/H and unresolved/negative states remain separate"},
            {"name": "adjudication", "rule": "current library state, structure relations and review context are preserved; verdicts never change support and generated projections cannot write back"},
        ],
        "invariants": [
            "feature identity is (entry,uid), never wavelength or prose",
            "computed semantics never overwrite expert semantics",
            "B support does not prove unique H",
            "source mineral and mechanism links are provenance context, never inherited target identity",
            "all declared source-mineral labels are retained as card-level context, not feature-specific attribution",
            "clay IR literature semantics remain source_context_only and never add positive support or target identity",
            "no qualified record does not mean qualified negative",
            "ratio features preserve depth_a/depth_b and source_uid links",
            "all generated objects have writeback_eligible=false",
        ],
    }
    return {
        "semantic_paradigm": paradigm,
        "semantic_packets": packets,
        "semantic_edges": edges,
        "summary": summary,
        "review_queue": review,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--ledger", type=Path, default=ROOT / "parse_review_ledger.csv")
    parser.add_argument("--no-adjudication", action="store_true", help="omit current review context while preserving library status")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    library = json.loads(args.library.read_text(encoding="utf-8"))
    adjudication = {}
    if not args.no_adjudication:
        import review_context as RC
        ledger = RC.ReviewLedger(args.ledger)
        adjudication = {
            sample["entry"]: RC.load_adjudication_context(library, sample["entry"], ledger)
            for sample in library["samples"]
        }
    output = build_projection(library, adjudication)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    for name in ("semantic_paradigm", "semantic_packets", "semantic_edges", "summary"):
        (out / f"{name}.json").write_text(
            json.dumps(output[name], ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8", newline="\n",
        )
    with (out / "review_queue.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["entry", "uid", "proposition_id", "severity", "code", "detail"])
        writer.writeheader()
        writer.writerows(output["review_queue"])
    print(json.dumps(output["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
