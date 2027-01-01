#!/usr/bin/env python3
"""Deterministic provenance and failure ledgers for candidate reasoning runs.

The manifest records what was executed and what remains unverified.  It never
turns sensitivity trajectories, role separation, or candidate counts into
independent scientific validation.
"""
import hashlib
import json
from pathlib import Path

SCHEMA = "reasoning-run-manifest/1.0"
TAXONOMY_SCHEMA = "spectral-failure-taxonomy/1.0"
TRAJECTORY_ROLES = {
    "parameter_sensitivity",
    "stochastic_agent_replicate",
    "orthogonal_implementation",
    "independent_record",
    "blinded_expert_review",
    "external_holdout",
}
ACTORS = {"deterministic", "human", "model", "hybrid", "unknown"}
DEFAULT_TAXONOMY = Path(__file__).resolve().parent / "failure_taxonomy.json"


def file_sha256(path):
    """Hash exact file bytes without modifying the source."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_taxonomy(path=None):
    path = Path(path or DEFAULT_TAXONOMY)
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("schema") != TAXONOMY_SCHEMA:
        raise ValueError("unsupported failure taxonomy schema")
    modes = value.get("failure_modes") or []
    codes = [mode.get("code") for mode in modes]
    if not codes or len(codes) != len(set(codes)) or any(not code for code in codes):
        raise ValueError("failure taxonomy codes must be nonempty and unique")
    for mode in modes:
        if not mode.get("required_evidence") or not mode.get("forbidden_inference"):
            raise ValueError(f"incomplete failure mode: {mode.get('code')}")
    return value


def trajectory(candidate_id, role, state, parameters, result_ref, independence_claim="not_independent"):
    """Describe one trajectory without converting it into a validation vote."""
    if role not in TRAJECTORY_ROLES:
        raise ValueError(f"unsupported trajectory role: {role}")
    if role in {"parameter_sensitivity", "stochastic_agent_replicate"} and independence_claim != "not_independent":
        raise ValueError(f"{role} cannot claim independence")
    if not candidate_id or not state or not result_ref:
        raise ValueError("trajectory candidate, state and result reference are required")
    return {
        "candidate_id": candidate_id,
        "trajectory_role": role,
        "state": state,
        "parameters": dict(parameters or {}),
        "result_ref": result_ref,
        "independence_claim": independence_claim,
        "majority_vote_used": False,
        "writeback_eligible": False,
    }


def failure_event(code, subject, detail, required_evidence=None, taxonomy=None):
    """Create a typed failure/remediation record from the closed taxonomy."""
    taxonomy = taxonomy or load_taxonomy()
    modes = {mode["code"]: mode for mode in taxonomy["failure_modes"]}
    if code not in modes:
        raise ValueError(f"unsupported failure mode: {code}")
    if not subject or not detail:
        raise ValueError("failure subject and detail are required")
    mode = modes[code]
    return {
        "code": code,
        "subject": subject,
        "detail": detail,
        "required_evidence": list(required_evidence or mode["required_evidence"]),
        "forbidden_inference": mode["forbidden_inference"],
        "writeback_eligible": False,
    }


def build_manifest(run_id, inputs, stages, trajectories, human_handoffs, failure_events, accounting, context_memory):
    """Build a deterministic manifest; runtime inputs are already observations."""
    if not run_id:
        raise ValueError("run_id is required")
    for stage in stages:
        if stage.get("actor") not in ACTORS:
            raise ValueError(f"unsupported stage actor: {stage.get('actor')}")
        if not stage.get("name") or not stage.get("status"):
            raise ValueError("every stage needs a name and status")
    for handoff in human_handoffs:
        if handoff.get("actor") not in ACTORS:
            raise ValueError(f"unsupported handoff actor: {handoff.get('actor')}")
    return {
        "schema": SCHEMA,
        "run_id": run_id,
        "inputs": inputs,
        "stages": stages,
        "trajectories": trajectories,
        "human_handoffs": human_handoffs,
        "failure_events": failure_events,
        "accounting": accounting,
        "context_memory": context_memory,
        "majority_vote_used": False,
        "posterior_probability_computed": False,
        "external_validation": False,
        "automatic_writeback": False,
        "writeback_eligible": False,
    }


def write_json(path, value):
    Path(path).write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8", newline="\n",
    )
