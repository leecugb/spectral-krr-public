#!/usr/bin/env python3
"""Source-mineral and mechanism context for stored spectral fingerprints.

The graph is a read-only projection of reviewed library metadata. A source
mineral is a provenance context, never an inherited target-sample identity.
Mechanism models and attribution labels remain candidates with their original
review status. No missing mechanism is invented and no object can write back.
"""
import re

import card_mechanism_synthesis as CMS

SCHEMA = "fingerprint-knowledge-context/1.2"
PROCESS_LABEL = re.compile(
    r"^(?:fe|fe2\+|fe3\+|oh|h2o|aloh|mgoh|co3|h3o|na|k|charge transfer|crystal field)$",
    re.I,
)


def normalize_identifier(value):
    """Return a stable, lower-case identifier while preserving the source label."""
    text = str(value or "").strip()
    normalized = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()
    if not normalized:
        normalized = re.sub(r"\s+", "_", text).lower()
    return normalized or "unresolved_source_mineral"


def source_mineral(sample):
    """Read all card-level source labels without treating them as target truth."""
    labels = []
    for value in sample.get("groups") or []:
        label = str(value).strip()
        if label and label not in labels:
            labels.append(label)
    ids = [normalize_identifier(label) for label in labels]
    return {
        # ``label``/``id`` retain the first declared value for schema compatibility.
        # They do not denote dominance or feature-specific mineral attribution.
        "label": labels[0] if labels else None,
        "id": ids[0] if ids else None,
        "labels": labels,
        "ids": ids,
        "source_entry": sample["entry"],
        "basis": "reviewed_library_sample_groups" if labels else "source_mineral_not_declared",
        "status": "source_declared" if labels else "not_declared",
        "membership_scope": "card_level_source_context_not_feature_specific_attribution",
        "multi_source_context": len(labels) > 1,
        "target_sample_mineral_inherited": False,
    }


def mechanism_context(sample, feature):
    """Attach only existing attributions and expert-given mechanism models."""
    uid = feature["uid"]
    attributions = []
    for value in feature.get("attributions") or []:
        label = str(value).strip()
        if not label:
            continue
        attributions.append({
            "label": label,
            "candidate_kind": "carrier_process_or_chemical_species" if PROCESS_LABEL.fullmatch(label) else "phase_or_untyped_attribution",
            "state": "source_claim_only_not_verified",
        })
    memberships = []
    links = []
    curated = CMS.CURATED_MODELS.get(sample["entry"])
    if curated:
        links = [dict(link) for link in curated.get("mechanism_links") or []]
        memberships.append({
            "model_id": curated["model_id"],
            "source_basis": curated["source_basis"],
            "membership_scope": (
                "diagnostic_combination_member"
                if uid in (curated.get("diagnostic_combination") or [])
                else "card_level_source_context"
            ),
            "diagnostic_combination_member": uid in (curated.get("diagnostic_combination") or []),
            "state": "expert_given_candidate_not_independently_verified",
        })
    if memberships:
        status = "expert_given_model_attached"
    elif attributions:
        status = "source_attribution_candidates_only"
    else:
        status = "not_declared"
    return {
        "attribution_candidates": attributions,
        "mechanism_memberships": memberships,
        "mechanism_links": links,
        "mechanism_status": status,
        "H_state": "not_independently_evaluated",
    }


def feature_context(sample, feature):
    """Return the complete source context for one ``(entry, uid)`` fingerprint."""
    return {
        "schema": SCHEMA,
        "identity": {"entry": sample["entry"], "uid": feature["uid"]},
        "source_mineral": source_mineral(sample),
        **mechanism_context(sample, feature),
        "target_H_inheritance_allowed": False,
        "writeback_eligible": False,
    }


def build_sample_graph(sample):
    """Build a source-knowledge graph while preserving typed endpoint identities."""
    contexts = [feature_context(sample, feature) for feature in sample.get("features") or []]
    source_context = source_mineral(sample)
    edges = []
    for context in contexts:
        identity = context["identity"]
        feature_node = f"{identity['entry']}:{identity['uid']}"
        mineral = context["source_mineral"]
        for mineral_id in mineral["ids"]:
            edges.append({
                "from": feature_node,
                "to": f"source_mineral:{mineral_id}",
                "type": "has_source_mineral_context",
                "membership_scope": mineral["membership_scope"],
                "target_attribution_allowed": False,
            })
        for attribution in context["attribution_candidates"]:
            edges.append({
                "from": feature_node,
                "to": f"source_attribution:{normalize_identifier(attribution['label'])}",
                "type": "has_source_attribution_candidate",
                "state": attribution["state"],
            })
        for membership in context["mechanism_memberships"]:
            edges.append({
                "from": feature_node,
                "to": f"mechanism_model:{membership['model_id']}",
                "type": "has_expert_mechanism_model_context",
                "state": membership["state"],
            })
        for link in context["mechanism_links"]:
            for source_uid in link.get("from") or []:
                for target_uid in link.get("to") or []:
                    edges.append({
                        "from": f"{sample['entry']}:{source_uid}",
                        "to": f"{sample['entry']}:{target_uid}",
                        "type": "expert_given_mechanism_link",
                        "relation_type": link.get("type"),
                        "basis": link.get("basis"),
                        "support_effect": link.get("support_effect"),
                        "independently_verified": False,
                    })
    unique_edges = []
    seen = set()
    for edge in edges:
        key = tuple(sorted((key, repr(value)) for key, value in edge.items()))
        if key not in seen:
            seen.add(key)
            unique_edges.append(edge)
    return {
        "schema": "fingerprint-source-knowledge-graph/1.2",
        "entry": sample["entry"],
        "feature_contexts": contexts,
        "edges": unique_edges,
        "summary": {
            "features": len(contexts),
            "source_mineral_declared": bool(source_context["ids"]),
            "source_mineral_context_count": len(source_context["ids"]),
            "multi_source_context": source_context["multi_source_context"],
            "source_context_scope": "card_level_not_feature_specific_attribution",
            "features_with_mechanism_model": sum(bool(row["mechanism_memberships"]) for row in contexts),
            "features_with_attribution_candidates": sum(bool(row["attribution_candidates"]) for row in contexts),
            "mechanism_links": sum(len(row["mechanism_links"]) for row in contexts),
            "edges": len(unique_edges),
            "target_mineral_inheritance_allowed": False,
            "writeback_eligible": False,
        },
    }


def _mechanistic_coherence(links, uids, satisfied):
    """Evaluate declared relations without treating graph topology as evidence."""
    declared = set(uids)
    traces = []
    for link in links:
        from_uids = list(link.get("from") or [])
        to_uids = list(link.get("to") or [])
        endpoints = from_uids + to_uids
        if link.get("support_effect") != "mechanistic_coherence":
            status = "context_only_support_effect_not_declared"
        elif not endpoints:
            status = "context_only_no_declared_endpoints"
        elif any(endpoint not in declared for endpoint in endpoints):
            status = "context_only_not_all_endpoints_are_rule_observations"
        elif all(endpoint in satisfied for endpoint in endpoints):
            status = "qualified_same_record_mechanistic_relation"
        else:
            status = "incomplete_or_conflicting_relation_not_support"
        traces.append({
            "from": from_uids,
            "to": to_uids,
            "type": link.get("type"),
            "basis": link.get("basis"),
            "support_effect": link.get("support_effect"),
            "status": status,
            "satisfied_endpoints": sorted(endpoint for endpoint in endpoints if endpoint in satisfied),
            "independent_evidence_established": False,
        })
    qualified = [row for row in traces if row["status"] == "qualified_same_record_mechanistic_relation"]
    return {
        "status": "strengthened_by_qualified_declared_relation" if qualified else "not_established",
        "qualified_relation_count": len(qualified),
        "relation_traces": traces,
        "support_scale": "ordinal_mechanistic_coherence_only",
        "statistical_confidence_computed": False,
        "independent_evidence_established": False,
        "candidate_state_changed": False,
    }


def combination_profile(feature_results, uids, satisfied):
    """Describe source context and qualified relations without promoting H."""
    groups = {}
    models = set()
    links = []
    supplied = 0
    for uid in uids:
        context = (feature_results.get(uid) or {}).get("knowledge_context")
        if not context:
            continue
        supplied += 1
        source = context.get("source_mineral") or {}
        mineral_contexts = list(zip(source.get("labels") or [], source.get("ids") or []))
        if not mineral_contexts and source.get("label"):
            # Backward-compatible reading of pre-v1.1 in-memory contexts.
            mineral_contexts = [(source["label"], source.get("id") or normalize_identifier(source["label"]))]
        if uid in satisfied:
            for mineral, mineral_id in mineral_contexts:
                key = mineral_id or normalize_identifier(mineral)
                groups.setdefault(key, {"source_mineral": mineral, "compatible_uids": set()})["compatible_uids"].add(uid)
        links.extend(context.get("mechanism_links") or [])
        if uid in satisfied:
            models.update(item["model_id"] for item in context.get("mechanism_memberships") or [])
    unique_links = []
    seen = set()
    for link in links:
        key = repr(sorted(link.items()))
        if key not in seen:
            seen.add(key)
            unique_links.append(link)
    group_rows = [dict(row, compatible_uids=sorted(row["compatible_uids"])) for _, row in sorted(groups.items())]
    return {
        "source_context_supplied_uid_count": supplied,
        "source_mineral_groups": group_rows,
        "compatible_source_mineral_group_count": len(group_rows),
        "compatible_mechanism_model_ids": sorted(models),
        "source_mechanism_link_count": len(unique_links),
        "source_mechanism_link_scope": "declared_links_on_supplied_rule_members_not_necessarily_satisfied",
        "source_mechanism_links": unique_links,
        "mechanistic_coherence": _mechanistic_coherence(unique_links, uids, satisfied),
        "source_context_only_not_target_attribution": True,
        "source_mineral_groups_are_feature_specific_attributions": False,
        "source_mineral_group_count_is_evidence_count": False,
        "source_mineral_diversity_is_independence": False,
        "mechanism_count_is_probability": False,
    }
