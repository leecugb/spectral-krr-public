#!/usr/bin/env python3
"""Read-only clay IR structural-semantic context for spectral reasoning.

Literature assignments are candidate context, not stored target fingerprints or
mineral truth. The registry never writes back and never changes B/H state.
"""
import argparse
import copy
import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_REGISTRY = ROOT / "reports" / "clay-ir-wavelength-semantic-v1" / "spectral_feature_semantics.json"
SCHEMA = "clay-ir-reasoning-context/1.1"
STATUSES = {"literature_assignment", "author_proposed", "debated", "geometry_only", "not_detected"}

# Explicit source relations only. No relation is inferred from wavelength alone.
RELATIONS = [
    {"from": ["PYR-001"], "to": ["PYR-007"], "type": "fundamental_to_first_overtone"},
    {"from": ["PYR-001"], "to": ["PYR-008"], "type": "fundamental_to_combination"},
    {"from": ["MIC-001"], "to": ["MIC-007"], "type": "fundamental_to_first_overtone"},
    {"from": ["MIC-001"], "to": ["MIC-008"], "type": "fundamental_to_combination"},
    {"from": ["KAO-004"], "to": ["KAO-022"], "type": "fundamental_to_first_overtone"},
    {"from": ["KAO-002"], "to": ["KAO-023"], "type": "fundamental_to_first_overtone"},
    {"from": ["KAO-003"], "to": ["KAO-024"], "type": "fundamental_to_first_overtone"},
    {"from": ["KAO-004", "KAO-002"], "to": ["KAO-026"], "type": "two_fundamentals_to_combination"},
    {"from": ["KAO-001"], "to": ["KAO-025"], "type": "fundamental_to_proposed_overtone_shoulder"},
    {"from": ["TAL-001"], "to": ["TAL-009"], "type": "fundamental_to_first_overtone"},
    {"from": ["TAL-001"], "to": ["TAL-013"], "type": "fundamental_and_deformation_to_combination"},
    {"from": ["TAL-001"], "to": ["TAL-014"], "type": "fundamental_and_bending_to_combination"},
    {"from": ["SER-003"], "to": ["SER-011"], "type": "fundamental_to_first_overtone"},
    {"from": ["SER-001"], "to": ["SER-012"], "type": "fundamental_to_first_overtone"},
]

FAMILY_TOKENS = (
    ("Illite/micas", ("illite", "muscovite", "celadonite", "vermiculite", "biotite", "phlogopite")),
    ("Chlorites", ("chlorite", "clinochlore", "ripidolite", "sudoite")),
    ("Pyrophyllite", ("pyrophyllite", "pyrophyl")),
    ("Talc", ("talc",)),
    ("Kaolin", ("kaolinite", "kaol", "dickite", "nacrite", "halloysite")),
    ("Serpentine", ("serpentine", "chrysotile", "lizardite")),
    ("Nontronites", ("nontronite", "ferruginous smectite")),
    ("Dioctahedral smectites", ("beidellite", "montmorillonite", "smectite")),
    ("Trioctahedral smectites", ("hectorite", "saponite", "griffithite")),
    ("Palygorskite/sepiolite", ("palygorskite", "sepiolite")),
)


def _parts(value):
    return [float(part) for part in str(value).replace("-", "–").split("–")]


def _expected_wavelength(band):
    values = [10000.0 / value for value in _parts(band)]
    return "–".join(f"{value:.4f}" for value in reversed(values))


def _validate_tolerance(value, name, allow_zero=True):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    if value < 0 or (not allow_zero and value == 0):
        raise ValueError(f"{name} has invalid sign or zero value")


def validate_registry(payload):
    if payload.get("schema") != "clay-ir-wavelength-semantic/1.0":
        raise ValueError("unsupported clay IR semantic schema")
    features = payload.get("features") or []
    if len(features) != payload.get("feature_count") or not features:
        raise ValueError("clay IR feature count mismatch")
    ids = [row.get("feature_id") for row in features]
    if len(ids) != len(set(ids)) or any(not value for value in ids):
        raise ValueError("clay IR feature IDs must be nonempty and unique")
    for row in features:
        if row.get("assignment_status") not in STATUSES:
            raise ValueError(f"unknown assignment status: {row.get('feature_id')}")
        if row.get("regime") not in {"MIR", "NIR"}:
            raise ValueError(f"unknown IR regime: {row.get('feature_id')}")
        if not 107 <= row.get("source_printed_page", 0) <= 149:
            raise ValueError(f"source page outside chapter: {row.get('feature_id')}")
        if row.get("wavelength_um") != _expected_wavelength(row["wavenumber_cm_1"]):
            raise ValueError(f"wavenumber/wavelength mismatch: {row.get('feature_id')}")
        if row.get("writeback_eligible") is True:
            raise ValueError("clay IR knowledge cannot enable writeback")
    relation_ids = set(ids)
    for relation in RELATIONS:
        endpoints = relation["from"] + relation["to"]
        if not endpoints or any(uid not in relation_ids for uid in endpoints):
            raise ValueError(f"relation endpoint missing: {relation}")
    return payload


@lru_cache(maxsize=1)
def load_registry(path=DEFAULT_REGISTRY):
    path = Path(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    validate_registry(payload)
    payload = copy.deepcopy(payload)
    payload["_source_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return payload


def family_scope(sample_or_entry):
    """Read all card groups first; entry text is only a fallback scope."""
    if isinstance(sample_or_entry, dict):
        entry = sample_or_entry.get("entry")
        groups = list(sample_or_entry.get("groups") or [])
        texts = groups + ([entry] if entry else [])
        basis = "sample_groups_then_entry"
    else:
        entry = sample_or_entry
        groups = []
        texts = [entry] if entry else []
        basis = "entry_fallback"
    lowered = [str(text).lower() for text in texts if text]
    families = [
        family for family, tokens in FAMILY_TOKENS
        if any(token in text for token in tokens for text in lowered)
    ]
    return {
        "families": families,
        "state": "source_family_scope_declared" if families else "not_applicable_source_family_not_mapped",
        "basis": basis,
        "source_labels": groups,
        "target_mineral_identity_inherited": False,
    }


def regime_for_wavelength(wavelength_um):
    if not isinstance(wavelength_um, (int, float)) or isinstance(wavelength_um, bool) or not math.isfinite(wavelength_um):
        return None
    if 1.25 <= wavelength_um < 2.5:
        return "NIR"
    if 2.5 <= wavelength_um <= 25.0:
        return "MIR"
    return None


def _interval(row):
    values = _parts(row["wavelength_um"])
    return min(values), max(values)


def _band_tolerance(row, base_tolerance, resolution_cm_1=4.0):
    _validate_tolerance(resolution_cm_1, "resolution_cm_1", allow_zero=False)
    values = _parts(row["wavenumber_cm_1"])
    converted = [
        abs(10000.0 / (value - resolution_cm_1) - 10000.0 / value)
        for value in values if value > resolution_cm_1
    ]
    return max([base_tolerance] + converted)


def _distance(observation, row, base_tolerance):
    lower, upper = _interval(row)
    if lower <= observation <= upper:
        distance = 0.0
    else:
        distance = min(abs(observation - lower), abs(observation - upper))
    tolerance = _band_tolerance(row, base_tolerance)
    return distance, tolerance, distance <= tolerance


def _candidate(row, distance, tolerance):
    return {
        "feature_id": row["feature_id"],
        "mineral_family": row["mineral_family"],
        "mineral_or_sample": row["mineral_or_sample"],
        "wavenumber_cm_1": row["wavenumber_cm_1"],
        "wavelength_um": row["wavelength_um"],
        "vibration_assignment": row["vibration_assignment"],
        "structural_semantics": row["structural_semantics"],
        "assignment_status": row["assignment_status"],
        "source_printed_page": row["source_printed_page"],
        "distance_to_source_interval_um": distance,
        "protocol_derived_tolerance_um": tolerance,
        "H_state": "not_independently_evaluated",
    }


def _match_one(wavelength, regime, allowed, tolerance, registry):
    if not isinstance(wavelength, (int, float)) or isinstance(wavelength, bool) or not math.isfinite(wavelength) or wavelength <= 0:
        return {"state": "not_applicable_nonfinite_wavelength", "candidate_contexts": [], "calculated_not_detected_contexts": []}
    if regime not in {"MIR", "NIR"}:
        return {"state": "not_applicable_regime_not_declared", "candidate_contexts": [], "calculated_not_detected_contexts": []}
    candidates = []
    not_detected = []
    for row in registry["features"]:
        if row["regime"] != regime or (allowed is not None and row["mineral_family"] not in allowed):
            continue
        distance, tolerance, accepted = _distance(wavelength, row, tolerance)
        if not accepted:
            continue
        candidate = _candidate(row, distance, tolerance)
        if row["assignment_status"] == "not_detected":
            not_detected.append(candidate)
        else:
            candidates.append(candidate)
    candidates.sort(key=lambda row: (row["distance_to_source_interval_um"], row["feature_id"]))
    not_detected.sort(key=lambda row: (row["distance_to_source_interval_um"], row["feature_id"]))
    state = (
        "source_candidate_context_available" if candidates
        else "calculated_not_detected_not_observed" if not_detected
        else "no_source_match_not_physical_absence"
    )
    return {"state": state, "candidate_contexts": candidates, "calculated_not_detected_contexts": not_detected}


def _relation_traces(matched_ids):
    traces = []
    for index, relation in enumerate(RELATIONS):
        endpoints = relation["from"] + relation["to"]
        if not any(uid in matched_ids for uid in endpoints):
            continue
        qualified = all(uid in matched_ids for uid in endpoints)
        traces.append({
            "relation_id": index,
            "from": relation["from"],
            "to": relation["to"],
            "type": relation["type"],
            "status": "qualified_source_relation_context" if qualified else "incomplete_not_a_relation_detection",
            "matched_endpoints": sorted(uid for uid in endpoints if uid in matched_ids),
            "support_effect": "source_context_only",
        })
    return traces


def evaluate_record(observations, families=None, tolerance_um=0.02, registry=None):
    """Evaluate a same-record observation set with complete relation gating."""
    registry = registry or load_registry()
    _validate_tolerance(tolerance_um, "tolerance_um")
    if isinstance(observations, (str, bytes)) or not isinstance(observations, (list, tuple)) or not observations:
        raise ValueError("observations must be a nonempty list of typed observations")
    if isinstance(families, str):
        raise ValueError("families must be a list of family identifiers, not a string")
    allowed = set(families) if families is not None else None
    base = {
        "schema": SCHEMA,
        "input": {"observations": observations, "families": families},
        "candidate_contexts": [],
        "calculated_not_detected_contexts": [],
        "relation_ids": [],
        "relation_traces": [],
        "source_match_count_is_confidence": False,
        "candidate_ranking_performed": False,
        "target_mineral_identity_assigned": False,
        "source_mineral_inheritance_allowed": False,
        "fingerprint_matching_performed": False,
        "H_state": "not_independently_evaluated",
        "B_state": "not_modified_by_context",
        "writeback_eligible": False,
    }
    if allowed is not None and not allowed:
        return dict(base, state="not_applicable_source_family_not_mapped")
    observation_results = []
    candidates = []
    not_detected = []
    for index, observation in enumerate(observations):
        if not isinstance(observation, dict):
            raise ValueError("each observation must be a typed mapping")
        result = _match_one(observation.get("wavelength_um"), observation.get("regime"), allowed, tolerance_um, registry)
        result = dict(result, observation_index=index)
        observation_results.append(result)
        candidates.extend(dict(row, observation_index=index) for row in result["candidate_contexts"])
        not_detected.extend(dict(row, observation_index=index) for row in result["calculated_not_detected_contexts"])
    matched_ids = {row["feature_id"] for row in candidates}
    traces = _relation_traces(matched_ids)
    if candidates:
        state = "source_candidate_context_available"
    elif not_detected:
        state = "calculated_not_detected_not_observed"
    else:
        states = {row["state"] for row in observation_results}
        state = states.pop() if len(states) == 1 else "no_source_match_not_physical_absence"
    return dict(
        base,
        state=state,
        candidate_contexts=candidates,
        calculated_not_detected_contexts=not_detected,
        observation_results=observation_results,
        relation_ids=[row["relation_id"] for row in traces if row["status"] == "qualified_source_relation_context"],
        relation_traces=traces,
        multiple_source_interpretations=len({row["structural_semantics"] for row in candidates}) > 1,
        candidate_ordering="observation_index_then_source_interval_distance_for_audit_not_confidence_rank",
    )


def evaluate_observation(wavelength_um, families=None, regime=None, tolerance_um=0.02, registry=None):
    """Return compatible source contexts for one observation without attribution."""
    result = evaluate_record(
        [{"wavelength_um": wavelength_um, "regime": regime}],
        families=families, tolerance_um=tolerance_um, registry=registry,
    )
    result["input"] = {"wavelength_um": wavelength_um, "families": families, "regime": regime}
    return result


def feature_context(sample, feature, registry=None):
    """Attach clay IR context to an existing card feature without changing B/H."""
    scope = family_scope(sample)
    vector = feature.get("vector") or {}
    base = {
        "schema": SCHEMA,
        "identity": {"entry": sample.get("entry"), "uid": feature.get("uid")},
        "declared_target_um": feature.get("wavelength"),
        "source_family_scope": scope,
        "candidate_contexts": [],
        "calculated_not_detected_contexts": [],
        "relation_ids": [],
        "relation_traces": [],
        "H_state": "not_independently_evaluated",
        "B_state": "not_modified_by_context",
        "target_H_inheritance_allowed": False,
        "source_mineral_inheritance_allowed": False,
        "writeback_eligible": False,
    }
    if feature.get("feature_type") != "band":
        return dict(base, state="not_applicable_feature_type")
    if feature.get("status") == "excluded_sample":
        return dict(base, state="not_applicable_excluded_sample")
    if feature.get("status") != "ok":
        return dict(base, state="not_applicable_geometry_unresolved")
    if not vector:
        return dict(base, state="declared_target_only_not_measured")
    if vector.get("cr_at_endpoint") is True:
        return dict(base, state="not_applicable_cr_endpoint_limited")
    wavelength = vector.get("cr_band_pos")
    if wavelength is None:
        wavelength = vector.get("band_pos")
    if not isinstance(wavelength, (int, float)) or isinstance(wavelength, bool) or not math.isfinite(wavelength):
        return dict(base, state="not_applicable_measured_band_position_missing")
    regime = regime_for_wavelength(wavelength)
    if regime is None:
        return dict(base, state="not_applicable_outside_chapter_wavelength_range")
    if scope["state"] != "source_family_scope_declared":
        return dict(base, state=scope["state"])
    evaluated = evaluate_observation(wavelength, scope["families"], regime, registry=registry)
    return dict(
        base,
        **{key: value for key, value in evaluated.items() if key not in {"schema", "identity", "source_family_scope"}},
        observation_basis="measured_cr_band_pos",
        raw_endpoint_limited=bool(vector.get("raw_at_endpoint")),
    )


def knowledge_graph(registry=None):
    registry = registry or load_registry()
    features = registry["features"]
    nodes = [{
        "id": row["feature_id"],
        "type": "literature_spectral_feature",
        "mineral_family": row["mineral_family"],
        "regime": row["regime"],
        "wavelength_um": row["wavelength_um"],
        "assignment_status": row["assignment_status"],
        "source_printed_page": row["source_printed_page"],
    } for row in features]
    edges = [dict(index=index, **relation, support_effect="source_context_only") for index, relation in enumerate(RELATIONS)]
    return {
        "schema": "clay-ir-source-knowledge-graph/1.1",
        "nodes": nodes,
        "edges": edges,
        "summary": {
            "feature_count": len(nodes),
            "relation_count": len(edges),
            "source_registry_sha256": registry["_source_sha256"],
            "source_network_selects_target_minerals": False,
            "source_network_adds_positive_support": False,
            "relations_are_independent_validation": False,
            "writeback_eligible": False,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wavelength-um", type=float)
    parser.add_argument("--wavenumber-cm-1", type=float)
    parser.add_argument("--regime", choices=["MIR", "NIR"])
    parser.add_argument("--family", action="append")
    parser.add_argument("--tolerance-um", type=float, default=0.02)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if (args.wavelength_um is None) == (args.wavenumber_cm_1 is None):
        raise ValueError("supply exactly one of wavelength-um or wavenumber-cm-1")
    wavelength = args.wavelength_um if args.wavelength_um is not None else 10000.0 / args.wavenumber_cm_1
    regime = args.regime or regime_for_wavelength(wavelength)
    result = evaluate_observation(wavelength, args.family, regime, args.tolerance_um)
    out = args.out.resolve()
    if out.exists() and any(out.iterdir()):
        raise RuntimeError("output directory must be new or empty")
    out.mkdir(parents=True, exist_ok=True)
    graph = knowledge_graph()
    receipt = {
        "result": result,
        "source_registry": str(DEFAULT_REGISTRY.relative_to(ROOT)),
        "source_registry_sha256": load_registry()["_source_sha256"],
        "main_library_modified": False,
        "adjudication_history_modified": False,
        "independent_validation": False,
    }
    (out / "context.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "knowledge_graph.json").write_text(json.dumps(graph, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"state": result["state"], "candidate_count": len(result["candidate_contexts"]), "qualified_relation_count": len(result["relation_ids"]), "out": str(out)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
