#!/usr/bin/env python3
"""Read-only adjudication context for semantic and reasoning packets.

Verdicts are workflow states, never evidence weights. Rationales are preserved as
immutable expert context and are not executable rules by themselves.

Malformed ledger rows fail closed with AdjudicationLedgerError (a ValueError
subclass) instead of silently dropping provenance, inventing defaults or
returning partial review context. Callers running many samples (such as
fingerprint_corpus_reasoning) catch this error per sample and account for it
explicitly without substituting fabricated review verdicts.
"""
import csv
from pathlib import Path

REQUIRED_LEDGER_COLUMNS = frozenset({"entry", "uid", "source_export_revision"})


class AdjudicationLedgerError(ValueError):
    """Raised when a ledger cannot supply trustworthy read-only review context."""

    def __init__(self, reason, message, *, entry=None, row_number=None, detail=None):
        super().__init__(message)
        self.reason = reason
        self.entry = entry
        self.row_number = row_number
        self.detail = detail

    def to_dict(self):
        return {
            "error_type": type(self).__name__,
            "reason": self.reason,
            "entry": self.entry,
            "row_number": self.row_number,
            "detail": self.detail,
            "message": str(self),
        }


def _source_export_revision(raw, entry, row_number):
    if raw is None or not str(raw).strip():
        return None
    text = str(raw).strip()
    try:
        # Reject non-integer literals such as "1.5", "abc" or boolean text.
        if text.lower() in {"true", "false"} or any(ch in text.lower() for ch in (".", "e")):
            raise ValueError(text)
        return int(text)
    except (TypeError, ValueError, OverflowError):
        raise AdjudicationLedgerError(
            "invalid_source_export_revision",
            f"invalid source_export_revision {raw!r} at {entry} row {row_number}",
            entry=entry, row_number=row_number, detail=str(raw),
        )


class ReviewLedger:
    """One CSV snapshot per run. Validate feature values only for the requested entry."""

    @classmethod
    def from_source(cls, source):
        return source if isinstance(source, cls) else cls(source)

    def __init__(self, path):
        self._rows = {}
        self._error = None
        try:
            with Path(path).open(encoding="utf-8-sig", newline="") as stream:
                self._index(csv.DictReader(stream, strict=True))
        except UnicodeDecodeError as error:
            self._error = AdjudicationLedgerError("ledger_encoding_error", str(error))
        except csv.Error as error:
            self._error = AdjudicationLedgerError("malformed_ledger_row", str(error))
        except OSError as error:
            self._error = AdjudicationLedgerError("ledger_read_error", str(error))
        except AdjudicationLedgerError as error:
            self._error = error

    def _index(self, reader):
        columns = reader.fieldnames or []
        missing = sorted(REQUIRED_LEDGER_COLUMNS - set(columns))
        if missing:
            raise AdjudicationLedgerError(
                "ledger_missing_required_columns",
                f"ledger missing required columns: {missing}", detail=missing,
            )
        if len(columns) != len(set(columns)):
            raise AdjudicationLedgerError("duplicate_ledger_columns", "duplicate ledger columns")
        for number, row in enumerate(reader, start=2):
            if None in row or None in row.values() or not row["entry"].strip():
                raise AdjudicationLedgerError(
                    "malformed_ledger_row",
                    f"structurally malformed ledger row {number} (field count mismatch or missing entry)",
                    row_number=number,
                )
            self._rows.setdefault(row["entry"], []).append((number, row))

    def rows_for(self, entry):
        # A structural error invalidates the whole snapshot, including earlier rows.
        if self._error is not None:
            error = self._error
            raise AdjudicationLedgerError(
                error.reason, str(error), entry=entry,
                row_number=error.row_number, detail=error.detail,
            )
        return self._rows.get(entry, ())


def load_adjudication_context(library, entry, ledger_path):
    """Return current sample/feature review context without changing evidence states.

    Raises AdjudicationLedgerError (subclass of ValueError) on missing required
    ledger columns, encoding failures, structurally malformed rows, nonnumeric
    source_export_revision values on rows for ``entry`` or duplicate ``(entry, uid)``
    rows. Rows belonging to other entries are not parsed for this context.
    """
    history = (library.get("version_control") or {}).get("history") or []
    events = [event for event in history if event.get("source_sample") == entry]
    latest = max(events, key=lambda event: event.get("revision", -1)) if events else {}
    sample_review = latest.get("review") or {}
    features = {}
    for row_number, row in ReviewLedger.from_source(ledger_path).rows_for(entry):
        uid = row.get("uid")
        if not uid or not uid.strip():
            raise AdjudicationLedgerError(
                "missing_ledger_uid",
                f"ledger row {row_number} for {entry} has no uid",
                entry=entry, row_number=row_number,
            )
        uid = uid.strip()
        if uid in features:
            raise AdjudicationLedgerError(
                "duplicate_current_adjudication_row",
                f"duplicate current adjudication row: {entry}/{uid}",
                entry=entry, row_number=row_number,
            )
        source_export_revision = _source_export_revision(
            row.get("source_export_revision"), entry, row_number,
        )
        features[uid] = {
            "verdict": row.get("verdict") or "pending",
            "rationale": row.get("note") or "",
            "reviewer": row.get("reviewer") or "",
            "reviewed_at": row.get("reviewed_at") or "",
            "confidence": row.get("review_confidence") or "not_assessed",
            "evidence_refs": [value for value in (row.get("review_evidence") or "").split(";") if value],
            "source_change_id": row.get("source_change_id") or None,
            "source_export_revision": source_export_revision,
            "recorded": True,
            "rationale_is_executable_rule": False,
            "verdict_is_evidence_weight": False,
            "support_weight": None,
            "writeback_eligible": False,
        }
    return {
        "schema": "spectral-adjudication-context/1.0",
        "entry": entry,
        "source_change_id": latest.get("change_id"),
        "source_export_revision": latest.get("source_export_revision"),
        "sample": {
            "verdict": sample_review.get("verdict") or "pending",
            "rationale": sample_review.get("rationale") or sample_review.get("note") or "",
            "reviewer": sample_review.get("reviewer") or "",
            "reviewed_at": sample_review.get("reviewed_at") or "",
            "confidence": sample_review.get("confidence") or "not_assessed",
            "evidence_refs": list(sample_review.get("evidence_refs") or []),
            "recorded": bool(latest),
        },
        "features": features,
        "missing_feature_review_is_not_negative_evidence": True,
        "verdict_changes_support": False,
        "rationale_automatically_becomes_rule": False,
        "main_library_modified": False,
        "writeback_eligible": False,
    }
