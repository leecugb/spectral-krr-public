#!/usr/bin/env python3
"""Validate append-only expert/laboratory feedback and prepare a new iteration.

The source discovery directory is never changed. A validated package creates a
new run directory containing a feedback receipt and a next-iteration plan. The
validator checks structure and payload integrity, but cannot prove that the
declared actor or independence is authentic. It never writes to the main
library or establishes scientific accuracy.

Durable feedback_id idempotency/deduplication:
- ``run_state.json`` carries ``processed_feedback`` (feedback_id -> package
  canonical SHA-256) forward along an iteration chain, and an external ledger
  (default ``<out parent>/spectral_feedback_ledger.json``, overridable via
  ``ledger_path`` / ``--ledger``) deduplicates submissions across sibling output
  directories without touching ``run_dir``.
- Resubmitting an already-recorded ``feedback_id`` raises DuplicateFeedbackError
  (a ValueError subclass) and writes nothing. Reusing a ``feedback_id`` for
  different package content raises ValueError. Neither path creates a new plan,
  increments received_feedback_count, or unlocks an iteration.
"""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re

SCHEMA = "spectral-feedback/1.0"
LEDGER_SCHEMA = "spectral-feedback-ledger/1.0"
DEFAULT_LEDGER_NAME = "spectral_feedback_ledger.json"
RUN_SCHEMA = "spectral-discovery-run/1.0"
HASH_FIELDS = ("source_sha256", "before_evidence_sha256", "payload_sha256")
INDEPENDENT_CHANNELS = {
    "independent_expert_blinded_review",
    "independent_proposition_adjudication",
    "new_measurement",
    "independent_structural_evidence",
}
UNLOCKING_DECISIONS = {"accept_candidate", "reject_candidate", "retain_unresolved"}


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def payload_sha256(payload):
    """Hash the canonical JSON payload, not its display formatting."""
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class DuplicateFeedbackError(ValueError):
    """Raised when an identical feedback_id is submitted more than once."""


def validate_feedback(package, candidate_ids, library_revision):
    """Fail closed on missing provenance, independence or adjudication fields."""
    if not isinstance(package, dict) or package.get("schema") != SCHEMA:
        raise ValueError("feedback schema must be spectral-feedback/1.0")
    required = (
        "feedback_id", "candidate_id", "actor_role", "observed_at",
        "independence", "source_library_revision", "human_adjudication",
        "writeback_eligible", "payload", *HASH_FIELDS,
    )
    missing = [field for field in required if field not in package]
    if missing:
        raise ValueError(f"missing feedback fields: {missing}")
    if not isinstance(package["feedback_id"], str) or not package["feedback_id"].strip():
        raise ValueError("feedback_id must be a non-empty string")
    if not isinstance(package["actor_role"], str) or not package["actor_role"].strip():
        raise ValueError("actor_role must be a non-empty string")
    if not isinstance(package["observed_at"], str):
        raise ValueError("observed_at must be an ISO-8601 timestamp string")
    try:
        datetime.fromisoformat(package["observed_at"].replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("observed_at must be a valid ISO-8601 timestamp") from exc
    if package["candidate_id"] not in candidate_ids:
        raise ValueError("feedback candidate is absent from the source snapshot")
    if package["source_library_revision"] != library_revision:
        raise ValueError("feedback library revision does not match the source snapshot")
    for field in HASH_FIELDS:
        if not re.fullmatch(r"[0-9a-f]{64}", str(package[field])):
            raise ValueError(f"{field} must be a lowercase SHA-256 digest")
    if package["payload_sha256"] != payload_sha256(package["payload"]):
        raise ValueError("payload_sha256 does not match the canonical JSON payload")
    if package["writeback_eligible"] is not False:
        raise ValueError("feedback must remain ineligible for automatic writeback")
    adjudication = package["human_adjudication"]
    if not isinstance(adjudication, dict) or adjudication.get("completed") is not True:
        raise ValueError("human adjudication must be explicitly completed")
    if adjudication.get("decision") not in UNLOCKING_DECISIONS | {"request_more_evidence"}:
        raise ValueError("unknown human adjudication decision")
    can_unlock = (
        package["independence"] in INDEPENDENT_CHANNELS
        and adjudication["decision"] in UNLOCKING_DECISIONS
    )
    return can_unlock


def _read_ledger(ledger_path):
    ledger_path = Path(ledger_path)
    if not ledger_path.exists():
        return {"schema": LEDGER_SCHEMA, "feedback": {}}
    ledger = _load(ledger_path)
    if not isinstance(ledger, dict) or ledger.get("schema") != LEDGER_SCHEMA or not isinstance(ledger.get("feedback"), dict):
        raise ValueError(f"invalid feedback ledger: {ledger_path}")
    return ledger


def _write_ledger_atomic(ledger_path, ledger):
    ledger_path = Path(ledger_path)
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = ledger_path.with_name(ledger_path.name + f".tmp-{os.getpid()}")
    try:
        temporary.write_text(
            json.dumps(ledger, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8", newline="\n",
        )
        os.replace(temporary, ledger_path)
    finally:
        if temporary.exists():
            temporary.unlink()


def prepare_next_iteration(run_dir, feedback, out, ledger_path=None):
    """Validate feedback and write a separate, resumable research-plan state.

    Deduplicates on feedback_id using both the incoming run_state's
    ``processed_feedback`` chain state and the durable external ledger (default
    ``<out parent>/spectral_feedback_ledger.json``). Never modifies ``run_dir``
    and never enables automatic writeback.
    """
    run_dir = Path(run_dir).resolve()
    out = Path(out).resolve()
    ledger_path = Path(ledger_path).resolve() if ledger_path is not None else out.parent / DEFAULT_LEDGER_NAME
    run_state = _load(run_dir / "run_state.json")
    research_plan = _load(run_dir / "research_plan.json")
    candidates = _load(run_dir / "candidate_packets.json")
    evolved = _load(run_dir / "evolved_candidates.json")
    candidate_ids = {
        *(candidate["candidate_id"] for candidate in candidates),
        *(candidate["id"] for candidate in evolved),
    }
    revision = research_plan["library_revision"]
    can_unlock = validate_feedback(feedback, candidate_ids, revision)
    adjudication = feedback["human_adjudication"]
    feedback_id = feedback["feedback_id"]
    package_digest = payload_sha256(feedback)

    chain_processed = dict(run_state.get("processed_feedback") or {})
    ledger = _read_ledger(ledger_path)
    ledger_feedback = ledger["feedback"]
    for source, store in (("run state", chain_processed), ("ledger", ledger_feedback)):
        if feedback_id in store:
            recorded_digest = store[feedback_id] if source == "run state" else store[feedback_id].get("package_sha256")
            if recorded_digest != package_digest:
                raise ValueError(f"feedback_id {feedback_id} was already recorded with different package content")
            raise DuplicateFeedbackError(f"duplicate feedback_id {feedback_id}: already recorded in {source}; no new plan or unlock created")

    next_state = dict(run_state)
    next_state.update({
        "iteration": run_state["iteration"] + 1,
        "status": "ready_for_iteration" if can_unlock else "awaiting_external_feedback",
        "received_feedback_count": run_state.get("received_feedback_count", 0) + 1,
        "last_feedback_id": feedback_id,
        "processed_feedback": {**chain_processed, feedback_id: package_digest},
        "next_iteration": {
            "allowed": can_unlock,
            "unlock_conditions": [
                "preserve_the_new_feedback_and_parent_snapshot",
                "reenter_reflection_for_all_affected_candidates",
                "obtain_human_approval_before_any_subsequent_library_version",
            ],
        },
        "automatic_writeback": False,
    })
    plan = {
        "schema": RUN_SCHEMA,
        "iteration": next_state["iteration"],
        "parent_snapshot": research_plan["input_sha256"],
        "library_revision": revision,
        "feedback_id": feedback["feedback_id"],
        "candidate_id": feedback["candidate_id"],
        "feedback_independence": feedback["independence"],
        "human_decision": adjudication["decision"],
        "status": next_state["status"],
        "required_stages": [
            "register_feedback_in_context_memory",
            "reenter_reflection_for_affected_candidate",
            "generate_only_nonduplicate_candidates_if_needed",
            "review_evidence_before_any_ranking",
            "human_adjudication_before_any_new_library_version",
        ],
        "scientific_accuracy_established": False,
        "automatic_writeback": False,
    }
    out.mkdir(parents=True, exist_ok=False)
    for name, value in (
        ("feedback_package.json", feedback),
        ("next_iteration_plan.json", plan),
        ("run_state.json", next_state),
        ("feedback_receipt.json", {
            "schema": RUN_SCHEMA,
            "feedback_id": feedback_id,
            "accepted_for_planning": True,
            "next_iteration_allowed": can_unlock,
            "source_directory_modified": False,
            "main_library_modified": False,
            "scientific_accuracy_established": False,
        }),
    ):
        (out / name).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8", newline="\n",
        )
    ledger_feedback[feedback_id] = {
        "package_sha256": package_digest,
        "candidate_id": feedback["candidate_id"],
        "output_directory": str(out),
    }
    _write_ledger_atomic(ledger_path, ledger)
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--feedback", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    parser.add_argument("--ledger", type=Path, default=None, help="durable feedback_id ledger path (default: <out parent>/spectral_feedback_ledger.json)")
    args = parser.parse_args()
    plan = prepare_next_iteration(args.run_dir, _load(args.feedback), args.out, ledger_path=args.ledger)
    print(json.dumps(plan, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
