#!/usr/bin/env python3
"""Expert-adjudicated fingerprint calibration without verdict-based support.

Use only checked geometry controls from saved cards, paired with the same
feature's expert text and stored fingerprint. Browser-local drafts are not
part of this snapshot. Ratio rows have no independent toggle. Prior verdicts
are retained for provenance and cannot add unchecked features.
Their corresponding expert semantic propositions, modifiers, roles, relations,
text and attribution candidates are valid calibration semantics as well.
Sentence anchoring is retained as provenance, not a feature or semantic veto.
Native evidence states remain unchanged: noise, coverage, position or measurement
replay failures do not overturn expert feature validity and do not confirm H.

This is same-library calibration, not independent validation. Positive reference
coverage cannot estimate specificity or mineralogical accuracy because the
current adjudication set does not provide a balanced, independent negative set.
"""
import argparse
import collections
import copy
import hashlib
import html
import re
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))

import analyze as A
import fingerprint_match as FM
import review_context as RC
import spectral_proposition_engine as SPE
import spectral_semantics as SS
from card_audit import B033_geometry as BG
from card_audit import adjudication_common as AC

SCHEMA = "expert-fingerprint-calibration/1.1"
REFERENCE_POLICY = "saved_geometry_checkbox_and_expert_semantics_v1"
# Mirrors MANUAL_FINGERPRINT_TYPES and ensureAvailabilityControl in workbench JS.
CHECKBOX_TYPES = frozenset({
    "band", "feature_region", "peak", "edge", "transmission_edge", "inflection",
    "upturn", "downturn", "flat_region", "saturation", "reflectance_feature",
})
POSITIVE_VERDICTS = frozenset({"agreed", "corrected"})
POSITIVE_PRESENT_STATES = frozenset({
    "support_on_qualified_record",
    "weak_support_on_qualified_record",
    "fingerprint_present_on_qualified_record",
    "shoulder_detected_candidate",
    "shoulder_detected_candidate_requires_review",
    "shoulder_CR_structure_present_raw_endpoint_limited",
    "shoulder_observation_available_for_review",
    "truncated_shoulder_observation_available_for_review",
    "series_observation_available_for_review",
    "ratio_observation_available_for_review",
    "slope_break_superposition_observation_available_for_review",
    "peak_observation_available_for_review",
    "edge_observation_available_for_review",
    "region_observation_available_for_review",
})
NEGATIVE_OR_MISMATCH_STATES = frozenset({
    "absence_contradicted_by_detected_band",
    "region_trend_semantic_mismatch",
    "region_trend_not_detected",
    "region_flat_structure_not_detected",
    "not_observed_on_qualified_record",
})
REFERENCE_METRICS = (
    "depth", "width", "ratio", "abs_slope", "left_half_width",
    "right_half_width", "prominence", "amplitude",
)


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha256(value):
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _quantile(values, fraction):
    values = sorted(values)
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    position = (len(values) - 1) * fraction
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    weight = position - lower
    return values[lower] * (1.0 - weight) + values[upper] * weight


def _distribution(values):
    values = [float(value) for value in values if _finite(value)]
    if not values:
        return None
    return {
        "n": len(values),
        "min": min(values),
        "q05": _quantile(values, 0.05),
        "q25": _quantile(values, 0.25),
        "median": _quantile(values, 0.50),
        "q75": _quantile(values, 0.75),
        "q95": _quantile(values, 0.95),
        "max": max(values),
        "decision_threshold": False,
        "reference_only": True,
    }


def _semantic_packet(sample, feature):
    return SS.build_packet(sample, feature)


def _with_effective_source(feature, curves):
    """Resolve a legacy missing source only from an unambiguous saved curve map."""
    source = feature.get("source") or {}
    if source.get("record") and source.get("sensor") or not curves:
        return feature
    parts = (feature.get("spectral_fingerprint") or {}).get("parts") or []
    if len(curves) == 1 and parts and all(part.get("curve") == 0 for part in parts):
        record, raw = next(iter(curves.items()))
        if all(FM.canonical_sensor(part.get("sensor")) == FM.canonical_sensor(raw.get("sensor")) for part in parts):
            return dict(feature, source={
                **source, "record": record, "sensor": raw.get("sensor"),
                "measurement": raw.get("measurement"),
                "record_mapping_basis": "single_card_record_from_saved_fingerprint_curve_0",
                "source_field_not_modified": True,
            })
    return feature


def _card_availability_map(text, features):
    """Read initial checked states from the actual saved geometry rows."""
    handles = AC.json_variable(text, "HANDLES")
    declared = (AC.json_variable(text, "FINGERPRINT_AVAILABILITY")
                if "var FINGERPRINT_AVAILABILITY = " in text else {})
    rows = {}
    for match in FM.ROW_RE.finditer(text):
        uid = match["uid"]
        if uid in rows:
            raise ValueError(f"duplicate card row: {uid}")
        rows[uid] = match[0]
    if set(rows) != {f["uid"] for f in features}:
        raise ValueError("card and library feature identities differ")
    output = {}
    for feature in features:
        uid = feature["uid"]
        row = rows[uid]
        cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.S)
        if len(cells) < 7:
            raise ValueError(f"missing geometry cell: {uid}")
        kind = html.unescape(re.sub(r"<[^>]*>", "", cells[1])).strip().lower()
        if kind != feature.get("feature_type"):
            raise ValueError(f"card and library feature types differ: {uid}")
        if kind not in CHECKBOX_TYPES:
            output[uid] = False
            continue
        pre = FM.PRE_RE.search(row)
        payload = json.loads(html.unescape(pre[1])) if pre else {}
        if uid in declared:
            checked = declared[uid] is True
        elif handles.get(uid) is not None:
            checked = True
        else:
            parts = payload.get("parts")
            checked = payload.get("status") == "recorded" and isinstance(parts, list) and bool(parts)
        if checked:
            if payload != feature.get("spectral_fingerprint"):
                raise ValueError(f"checked card fingerprint differs from library: {uid}")
            fields = re.findall(r'<span class="semantic-(?:text|attribution)"[^>]*>(.*?)</span>', cells[4], re.S)
            expert = "".join(html.unescape(re.sub(r"<[^>]*>", "", field)) for field in fields).strip()
            if not expert or expert != (feature.get("semantic") or "").strip():
                raise ValueError(f"checked card expert semantic missing or differs from library: {uid}")
        output[uid] = checked
    return output


def _validity_declaration(feature, review, card_availability=None):
    # Standalone callers can supply the saved flag. A resolved card always wins.
    saved = feature.get("fingerprint_available") is True
    checkbox = feature.get("feature_type") in CHECKBOX_TYPES and (
        saved if card_availability is None else card_availability is True
    )
    explicit_checkbox = checkbox and saved
    default_checkbox = checkbox and not saved
    prior = bool(
        (review or {}).get("recorded")
        and (review or {}).get("verdict") in POSITIVE_VERDICTS
        and feature.get("status") == "ok"
    )
    basis = []
    if explicit_checkbox:
        basis.append("geometry_fingerprint_available_checkbox_checked")
    if default_checkbox:
        basis.append("card_runtime_default_checkbox_checked")
    return {
        "fingerprint_available_checkbox_checked": checkbox,
        "fingerprint_available_explicit_field_checked": explicit_checkbox,
        "card_runtime_default_checkbox_checked": default_checkbox,
        "prior_adjudicated_ok_reference": prior,
        "feature_validity_basis": basis,
        "feature_validity_declared": bool(basis),
        "checkbox_unchecked_or_unspecified_means_physical_absence": False,
    }


def eligibility(sample, feature, review, curves=None, card_availability=None):
    """Return explicit inclusion state and stable exclusion reason codes."""
    reasons = []
    review = review or {}
    declaration = _validity_declaration(feature, review, card_availability)
    if not declaration["feature_validity_declared"]:
        reasons.append("no_independent_geometry_checkbox" if feature.get("feature_type") not in CHECKBOX_TYPES
                       else "geometry_checkbox_not_checked")
    if not isinstance(feature.get("semantic"), str) or not feature["semantic"].strip():
        reasons.append("expert_semantic_missing")
    fingerprint = feature.get("spectral_fingerprint") or {}
    parts = fingerprint.get("parts") or []
    if fingerprint.get("status") != "recorded" or not parts:
        reasons.append("recorded_fingerprint_parts_missing")
    # Sentence anchoring is a semantic-provenance axis, not a veto on an
    # explicitly adjudicated usable spectral fingerprint.
    if feature.get("feature_type") not in SS.TYPE_MAP:
        reasons.append("semantic_type_not_executable")
    else:
        packet = _semantic_packet(sample, feature)
        if any(issue.get("severity") == "error" for issue in SS._validation(sample, feature, SS._fingerprint_parts(feature))):
            reasons.append("semantic_packet_validation_error")
        if packet["source_proposition"]["type"] == "untyped_observation":
            reasons.append("semantic_type_not_executable")
    source = feature.get("source") or {}
    if feature.get("polarity") not in {"present", "absent"}:
        reasons.append("polarity_not_explicit")
    if not source.get("record") or not source.get("sensor"):
        reasons.append("declared_source_record_missing")
    elif curves is not None and source["record"] not in curves:
        reasons.append("declared_source_record_not_in_card")
    elif curves is not None:
        raw = curves[source["record"]]
        if FM.canonical_sensor(raw.get("sensor")) != FM.canonical_sensor(source.get("sensor")):
            reasons.append("declared_source_sensor_mismatch")
        if source.get("measurement") and raw.get("measurement") and source["measurement"] != raw["measurement"]:
            reasons.append("declared_source_measurement_mismatch")
    for part in parts:
        if not _finite(part.get("left")) or not _finite(part.get("right")) or not part["left"] < part["right"]:
            reasons.append("fingerprint_interval_invalid")
            break
        if source.get("sensor") and FM.canonical_sensor(part.get("sensor")) != FM.canonical_sensor(source.get("sensor")):
            reasons.append("fingerprint_source_sensor_mismatch")
            break
    return not reasons, reasons


def _semantic_scope(sample, feature):
    sentences = {sentence.get("id"): sentence.get("text") for sentence in sample.get("sentences") or []}
    sentence_ids = feature.get("sentence_ids") or []
    resolved = bool(sentence_ids) and all(sentences.get(sid) is not None for sid in sentence_ids)
    if resolved:
        source = "resolved_source_sentences"
        state = "sentence_anchored_expert_semantics"
    elif feature.get("semantic"):
        source = "feature_level_expert_semantic"
        state = "adjudicated_feature_semantics_without_resolved_sentence_anchor"
    elif feature.get("computed_semantic"):
        source = "adjudicated_card_displayed_semantics"
        state = "adjudicated_displayed_semantics_without_sentence_anchor"
    else:
        source = "structured_feature_semantic_fields"
        state = "structured_semantics_valid_text_not_recorded"
    return {
        "semantic_anchor_state": state,
        "semantic_text_source": source,
        "resolved_sentence_anchor": resolved,
        "expert_semantic_validity": "valid_expert_semantics",
        "semantic_validity_unresolved": False,
        "sentence_anchor_required_for_B_validity": False,
        "sentence_anchor_required_for_semantic_validity": False,
        "feature_validity_depends_on_semantic_anchor": False,
        "semantic_validity_depends_on_algorithmic_replay": False,
        "semantic_validity_proves_unique_H": False,
    }


def _validity_axes(calibration_class):
    replay_concordant = calibration_class in {
        "concordant_positive_observation",
        "concordant_saved_fingerprint_observation",
        "concordant_qualified_non_detection_not_physical_absence",
    }
    return {
        "expert_feature_validity": "valid_spectral_feature",
        "feature_validity_layer": "B",
        "feature_validity_source": "checked_fingerprint_available_checkbox_and_or_prior_explicit_adjudicated_usable_reference",
        "feature_validity_unresolved": False,
        "expert_semantic_validity": "valid_expert_semantics",
        "semantic_validity_unresolved": False,
        "algorithmic_replay_unresolved_implies_semantic_invalid": False,
        "expert_semantic_validity_is_external_H_confirmation": False,
        "algorithmic_replay_unresolved": not replay_concordant,
        "algorithmic_replay_unresolved_implies_feature_invalid": False,
        "expert_validity_is_statistical_confidence": False,
        "expert_validity_proves_H_identity_or_mechanism": False,
    }


def _reference_row(sample, feature, review, card_availability=None):
    packet = _semantic_packet(sample, feature)
    fingerprint = feature.get("spectral_fingerprint") or {}
    source_proposition = copy.deepcopy(packet["source_proposition"])
    source_proposition.update({
        "expert_semantic_validity": "valid_expert_semantics",
        "semantic_validity_unresolved": False,
        "semantic_validity_scope": "type_target_polarity_modifiers_roles_relations_text_and_attribution_candidates",
        "semantic_validity_is_external_H_confirmation": False,
    })
    for candidate in source_proposition.get("attribution_candidates") or []:
        candidate["state"] = "expert_adjudicated_semantic_candidate_not_independently_verified"
        candidate["expert_semantic_validity"] = "valid_expert_semantics"
        candidate["unique_H_confirmed"] = False
    structure_relation = copy.deepcopy(packet.get("structure_relation") or {})
    if structure_relation.get("state") != "not_declared":
        structure_relation["state"] = "expert_adjudicated_valid_structure_semantics"
    structure_relation["expert_semantic_validity"] = "valid_expert_semantics"
    structure_relation["semantic_validity_unresolved"] = False
    structure_relation["independent_physical_verification_implied"] = False
    return {
        "identity": packet["identity"],
        **_semantic_scope(sample, feature),
        **_validity_declaration(feature, review, card_availability),
        "expert_feature_validity": "valid_spectral_feature",
        "feature_validity_layer": "B",
        "source_proposition": source_proposition,
        "source_record": {
            "record": feature["source"]["record"],
            "sensor": feature["source"].get("sensor"),
            "measurement": feature["source"].get("measurement"),
            "record_mapping_basis": feature["source"].get("record_mapping_basis", "feature_source_record"),
            "source_field_not_modified": feature["source"].get("source_field_not_modified", False),
        },
        "adjudication": {
            "verdict": review.get("verdict"),
            "rationale": review.get("rationale") or "",
            "reviewer": review.get("reviewer") or "",
            "reviewed_at": review.get("reviewed_at") or "",
            "source_change_id": review.get("source_change_id"),
            "source_export_revision": review.get("source_export_revision"),
            "recorded": review.get("recorded") is True,
            "confidence": review.get("confidence") or "not_assessed",
            "evidence_refs": list(review.get("evidence_refs") or []),
            "rationale_is_executable_rule": False,
            "verdict_is_evidence_weight": False,
            "support_weight": None,
            "writeback_eligible": False,
        },
        "reference_status": feature.get("status"),
        "sample_exclusion_context_retained": feature.get("status") == "excluded_sample",
        "independent_scalar_geometry_applicable": feature.get("status") != "composite_member_resolved",
        "checkbox_validity_depends_on_native_geometry_status": False,
        "reference_vector": feature.get("vector") or {},
        "geometry_profile": feature.get("geometry_profile"),
        "structure_relation": structure_relation,
        "fingerprint_parts": [
            {
                "role": part.get("role"), "source_uid": part.get("source_uid"),
                "curve": part.get("curve"), "sensor": part.get("sensor"),
                "left": part.get("left"), "right": part.get("right"),
                "point_count": part.get("point_count"), "sha256": part.get("sha256"),
            }
            for part in fingerprint.get("parts") or []
        ],
        "calibration_reference_only": True,
        "writeback_eligible": False,
    }


def compile_references(library, ledger_path, cards_dir=None):
    """Compile current explicit references and account for every other feature."""
    repository = SPE.CardRepository(cards_dir if cards_dir is not None else ROOT / "sample_parse_cards_20261022/sample_parse_cards")
    ledger = RC.ReviewLedger.from_source(ledger_path)
    references, exclusions, context_errors = [], [], []
    cards_by_entry = {}
    card_runtime_checked_feature_count = 0

    def exclude(sample, feature, review, reasons, detail=None):
        row = {
            "identity": {"entry": sample["entry"], "uid": feature["uid"]},
            "reason_codes": reasons,
            "primary_reason": reasons[0],
            "verdict": (review or {}).get("verdict", "unavailable"),
            "feature_status": feature.get("status"),
            "excluded_from_calibration_not_negative_evidence": True,
        }
        if detail:
            row["detail"] = detail
        exclusions.append(row)

    for sample in library["samples"]:
        try:
            context = RC.load_adjudication_context(library, sample["entry"], ledger)
        except Exception as error:
            context_errors.append({
                "entry": sample["entry"], "reason": getattr(error, "reason", "adjudication_context_load_error"),
                "error_type": type(error).__name__, "message": str(error),
            })
            for feature in sample.get("features") or []:
                exclude(sample, feature, None, ["adjudication_context_load_error"], str(error))
            continue
        curves, resolved, card_error = None, None, None
        availability, source_card = {}, None
        try:
            resolved = repository.curves(sample["entry"])
            curves = resolved["curves"]
            source_card = Path(repository.cards_dir) / resolved["card"]
            cards_by_entry[sample["entry"]] = source_card.name
            availability = _card_availability_map(
                source_card.read_text(encoding="utf-8"), sample.get("features") or [],
            )
            card_runtime_checked_feature_count += sum(availability.values())
        except Exception as error:
            card_error = {"error_type": type(error).__name__, "message": str(error)}
            context_errors.append({"entry": sample["entry"], "reason": "card_curve_load_error", **card_error})
        for feature in sample.get("features") or []:
            review = context["features"].get(feature["uid"])
            executable_feature = _with_effective_source(feature, curves)
            if card_error is not None:
                exclude(sample, feature, review, ["card_curve_load_error"], card_error["message"])
                continue
            included, reasons = eligibility(
                sample, executable_feature, review, curves,
                card_availability=availability.get(feature["uid"]),
            )
            integrity = None
            if included:
                integrity = _integrity(executable_feature, source_card)
                if not integrity["all_recorded_and_hash_valid"]:
                    included, reasons = False, ["fingerprint_integrity_invalid"]
            if included:
                row = _reference_row(
                    sample, executable_feature, review,
                    card_availability=availability.get(feature["uid"]),
                )
                if integrity is not None:
                    row["fingerprint_integrity"] = integrity
                references.append(row)
            else:
                exclude(sample, feature, review, reasons)
    identities = [(row["identity"]["entry"], row["identity"]["uid"]) for row in references]
    if len(identities) != len(set(identities)):
        raise ValueError("duplicate calibration reference identity")
    return {
        "schema": SCHEMA,
        "library_revision": library["version_control"]["revision"],
        "references": references,
        "exclusions": exclusions,
        "context_errors": context_errors,
        "card_runtime_checked_feature_count": card_runtime_checked_feature_count,
        "cards_by_entry": cards_by_entry,
        "baseline_sha256": _sha256(references),
        "main_library_modified": False,
    }


class DeclaredRecordRepository:
    """Restrict a repository to the declared record and optional official samples."""

    def __init__(self, base, record, official_source=None):
        self.base = base
        self.record = record
        self.cards_dir = base.cards_dir
        self.official_source = official_source

    def curves(self, entry):
        resolved = self.base.curves(entry)
        if self.record not in resolved["curves"]:
            raise ValueError(f"declared source record unavailable: {self.record}")
        raw = resolved["curves"][self.record]
        if self.official_source is not None:
            official = self.official_source.load(self.record, raw.get("sensor"))
            raw = dict(raw, x=official["x"], y=official["y"], official_provenance=official["provenance"])
        return dict(resolved, curves={self.record: raw})


class OfficialRecordSource:
    """Load local splib07a source records and their sensor-specific wavelength axes."""

    AXES = {
        "ASDNG": "splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt",
        "ASDFR": "splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt",
        "ASDHR": "splib07a_Wavelengths_ASD_0.35-2.5_microns_2151_ch.txt",
        "BECK": "splib07a_Wavelengths_BECK_Beckman_0.2-3.0_microns.txt",
        "NIC4": "splib07a_Wavelengths_NIC4_Nicolet_1.12-216microns.txt",
    }

    def __init__(self, root):
        self.root = Path(root)
        self._index = None
        self._cache = {}

    def _paths(self):
        if self._index is None:
            self._index = {}
            for path in self.root.rglob("*.txt"):
                if "errorbars" not in path.parts:
                    self._index.setdefault(path.name, []).append(path)
        return self._index

    def _one(self, name):
        matches = self._paths().get(name) or []
        if len(matches) != 1:
            raise ValueError(f"official source match count for {name}: {len(matches)}")
        return matches[0]

    def load(self, record, sensor):
        key = (record, sensor)
        if key in self._cache:
            return self._cache[key]
        if sensor not in self.AXES:
            raise ValueError(f"unsupported official sensor: {sensor}")
        record_path = self._one(record)
        axis_path = self._one(self.AXES[sensor])
        x, y = BG.numeric_values(axis_path), BG.numeric_values(record_path)
        if len(x) != len(y):
            raise ValueError(f"official axis/data length mismatch: {record}")
        pairs = [(a, b) for a, b in zip(x, y) if _finite(a) and _finite(b) and b > -1e30]
        if len(pairs) < 2:
            raise ValueError(f"official record has no usable samples: {record}")
        value = {
            "x": [pair[0] for pair in pairs], "y": [pair[1] for pair in pairs],
            "provenance": {
                "data_source": "local_official_splib07a",
                "record": str(record_path.relative_to(self.root)),
                "record_sha256": hashlib.sha256(record_path.read_bytes()).hexdigest(),
                "axis": str(axis_path.relative_to(self.root)),
                "axis_sha256": hashlib.sha256(axis_path.read_bytes()).hexdigest(),
                "invalid_sentinel_policy": "drop_nonfinite_and_y_le_-1e30",
            },
        }
        self._cache[key] = value
        return value


def _classify(evaluation, polarity):
    state = evaluation.get("state")
    records = evaluation.get("records") or []
    statuses = {record.get("status") for record in records}
    availability = evaluation.get("diagnostic_availability") or ""
    if (state and state.startswith("unresolved_not_testable_")) or availability.startswith("not_testable_"):
        return "measurement_or_optical_context_unresolved"
    if polarity == "absent" and state == "absence_not_detected_above_threshold":
        return "concordant_qualified_non_detection_not_physical_absence"
    if state == "ratio_observation_available_for_review":
        if polarity == "present" and evaluation.get("ratio_range_accepted") is True:
            return "concordant_positive_observation"
        return "ratio_geometry_available_reference_range_not_tested"
    if polarity == "present" and state in POSITIVE_PRESENT_STATES:
        return "concordant_positive_observation"
    if state in NEGATIVE_OR_MISMATCH_STATES:
        return "negative_or_semantic_mismatch"
    if "position_mismatch_review" in statuses or (state and "position_mismatch" in state):
        return "position_compatibility_review"
    if state and state.startswith("ratio_unresolved_"):
        return "ratio_component_or_interval_unresolved"
    if state and state.startswith("region_"):
        return "region_semantic_or_coverage_review"
    if "noise_level" in statuses:
        return "noise_threshold_unresolved"
    return "coverage_geometry_or_execution_unresolved"


def _difference(left, right):
    if not _finite(left) or not _finite(right):
        return None
    return left - right


def _linear_endpoint_band_geometry(x, y, center, left, right):
    """Compatibility wrapper around the shared reviewed geometry protocol."""
    return BG.linear_endpoint_band_geometry(x, y, center, left, right)


def _exact_band_replay(feature, raw):
    vector = feature.get("vector") or {}
    parts = (feature.get("spectral_fingerprint") or {}).get("parts") or []
    if len(parts) != 1 or feature.get("geometry_profile") not in (None, "", "endpoint_windows"):
        return {"status": "not_applicable_specialized_or_multipart_geometry"}
    if vector.get("method") != "endpoint_windows":
        return {"status": "not_applicable_reference_method_not_endpoint_windows"}
    part = parts[0]
    if vector.get("continuum_method") not in {"linear_endpoint_ratio", "upper_hull_v1"}:
        return {"status": "not_testable_unknown_reference_continuum_method", "method": vector.get("continuum_method")}
    try:
        x, y, qa = A.clean_with_qa(raw["x"], raw["y"])
        segment = A.contiguous_segment(qa, part["left"], part["right"], tolerance=1e-6)
        if segment is None:
            return {"status": "not_testable_contiguous_interval", "input_qa": qa}
        replay = BG.band_geometry_by_method(
            x, y, feature["wavelength"], part["left"], part["right"],
            vector.get("continuum_method"),
        )
    except (ValueError, TypeError, KeyError) as error:
        return {"status": "geometry_replay_error", "error": str(error)}
    metrics = ("band_pos", "cr_band_pos", "raw_band_pos", "depth", "width", "full_left", "full_right", "ratio", "slope")
    differences = {key: _difference(replay.get(key), vector.get(key)) for key in metrics}
    complete = all(value is not None for value in differences.values())
    finite_differences = [abs(value) for value in differences.values() if value is not None]
    method_match = vector.get("continuum_method") == replay.get("continuum_method")
    within = complete and method_match and max(finite_differences) <= 1e-4
    return {
        "status": "replayed",
        "replay_function": "B033_geometry.band_geometry_by_method",
        "continuum_method_reference": vector.get("continuum_method"),
        "continuum_method_replay": replay.get("continuum_method"),
        "continuum_method_match": method_match,
        "complete_metric_comparison": complete,
        "differences_replay_minus_reference": differences,
        "max_abs_difference": max(finite_differences) if finite_differences else None,
        "within_diagnostic_numeric_tolerance": within,
        "diagnostic_numeric_tolerance_not_detection_threshold": 1e-4,
        "computed_modifier_candidates": A.modifier_candidates(replay),
        "replayed_vector": replay,
        "input_qa": qa,
    }


def _exact_edge_replay(feature, raw):
    """Replay an edge from its saved interval rather than free redetection."""
    vector = feature.get("vector") or {}
    parts = (feature.get("spectral_fingerprint") or {}).get("parts") or []
    if len(parts) != 1 or vector.get("method") != "edge_transition":
        return {"status": "not_applicable_saved_edge_protocol"}
    part = parts[0]
    try:
        x, y, qa = A.clean_with_qa(raw["x"], raw["y"])
        side_window = vector.get("side_window", 0.05)
        left = max(x[0], part["left"] - side_window)
        right = min(x[-1], part["right"] + side_window)
        segment = A.contiguous_segment(qa, left, right, tolerance=1e-6)
        if segment is None:
            return {"status": "not_testable_contiguous_edge_and_plateau_interval", "input_qa": qa}
        replay = BG.edge_transition_geometry(
            x, y, feature["wavelength"], part["left"], part["right"],
            side_window=side_window,
        )
    except (ValueError, TypeError, KeyError) as error:
        return {"status": "geometry_replay_error", "error": str(error)}
    required = (
        "edge_start", "edge_end", "edge_width", "delta", "amplitude",
        "max_slope", "max_slope_wavelength", "left_median", "right_median",
    )
    optional = ("absolute_max_slope", "absolute_max_slope_wavelength", "edge_span_reflectance")
    differences = {key: _difference(replay.get(key), vector.get(key)) for key in required + optional}
    complete = all(differences[key] is not None for key in required)
    finite_differences = [abs(value) for value in differences.values() if value is not None]
    method_match = vector.get("method") == replay.get("method")
    within = complete and method_match and max(finite_differences) <= 1e-4
    return {
        "status": "replayed",
        "replay_function": "B033_geometry.edge_transition_geometry",
        "method_match": method_match,
        "complete_metric_comparison": complete,
        "required_comparison_metrics": required,
        "differences_replay_minus_reference": differences,
        "max_abs_difference": max(finite_differences) if finite_differences else None,
        "within_diagnostic_numeric_tolerance": within,
        "diagnostic_numeric_tolerance_not_detection_threshold": 1e-4,
        "geometry_safe": not replay.get("direction_competing_extreme"),
        "replayed_vector": replay,
        "input_qa": qa,
    }


def _reconcile_saved_position(feature, evaluation, integrity, saved_replay):
    """Use saved geometry for reference compatibility while retaining nominal offset."""
    base_class = _classify(evaluation, feature.get("polarity"))
    replayed_vector = saved_replay.get("replayed_vector") or {}
    saved_position = replayed_vector.get("cr_band_pos", replayed_vector.get("max_slope_wavelength"))
    nominal_target = feature.get("wavelength")
    nominal_offset = _difference(saved_position, nominal_target)
    geometry_safe = saved_replay.get("geometry_safe", True) is True
    resolved = (
        base_class == "position_compatibility_review"
        and integrity["all_recorded_and_hash_valid"]
        and saved_replay.get("status") == "replayed"
        and saved_replay.get("within_diagnostic_numeric_tolerance") is True
        and geometry_safe
    )
    calibration_class = "concordant_saved_fingerprint_observation" if resolved else base_class
    return calibration_class, {
        "required": base_class == "position_compatibility_review",
        "resolved_by_actual_saved_fingerprint": resolved,
        "basis": "actual_saved_fingerprint_exact_geometry" if resolved else "generic_center_anchored_review_retained",
        "free_redetection_used_as_position_reference": False,
        "generic_native_state": evaluation.get("state"),
        "nominal_target_um": nominal_target,
        "saved_fingerprint_position_um": saved_position,
        "nominal_target_offset_um": nominal_offset,
        "nominal_target_within_generic_0.02um_tolerance": abs(nominal_offset) <= 0.02 if nominal_offset is not None else None,
        "nominal_target_semantics_overwritten": False,
        "saved_fingerprint_geometry_safe": geometry_safe,
    }, base_class


def _integrity(feature, source_card):
    try:
        parts = FM.feature_fingerprints(feature, source_card)
    except Exception as error:
        return {
            "part_count": 0, "all_recorded_and_hash_valid": False,
            "error": {"type": type(error).__name__, "message": str(error)}, "parts": [],
        }
    return {
        "part_count": len(parts),
        "all_recorded_and_hash_valid": bool(parts) and all(
            part.get("status") == "recorded" and part.get("part_hash_validated") is True
            and part.get("part_integrity_accepted", True)
            for part in parts
        ),
        "parts": [
            {
                "status": part.get("status"), "reason": part.get("reason"),
                "part_sha256": part.get("part_sha256"),
                "part_hash_validated": part.get("part_hash_validated"),
                "part_hash_unique": part.get("part_hash_unique"),
                "part_integrity_accepted": part.get("part_integrity_accepted"),
            }
            for part in parts
        ],
    }


def _profile(references, evaluations):
    by_identity = {
        (row["identity"]["entry"], row["identity"]["uid"]): row
        for row in evaluations
    }
    groups = collections.defaultdict(list)
    for reference in references:
        identity = reference["identity"]
        evaluation = by_identity.get((identity["entry"], identity["uid"]))
        sensor = reference["source_record"]["sensor"]
        vector = reference["reference_vector"]
        for key, value in (("all", "all"), ("feature_type", reference["source_proposition"]["feature_type"]), ("sensor", sensor)):
            groups[(key, str(value))].append((reference, evaluation))
        for modifier in reference["source_proposition"].get("modifiers") or []:
            groups[("modifier", modifier)].append((reference, evaluation))
    output = {}
    for (dimension, value), rows in sorted(groups.items()):
        metrics = {}
        for metric in REFERENCE_METRICS:
            distribution = _distribution([reference["reference_vector"].get(metric) for reference, _ in rows])
            if distribution:
                metrics[metric] = distribution
        offsets = _distribution([
            abs(reference["reference_vector"].get("center_offset_cr", reference["reference_vector"].get("center_offset")))
            if _finite(reference["reference_vector"].get("center_offset_cr", reference["reference_vector"].get("center_offset"))) else None
            for reference, _ in rows
        ])
        if offsets:
            metrics["absolute_reference_center_offset"] = offsets
        output.setdefault(dimension, {})[value] = {
            "reference_count": len(rows),
            "metrics": metrics,
            "calibration_classes": dict(sorted(collections.Counter(
                evaluation["calibration_class"] for _, evaluation in rows if evaluation
            ).items())),
            "independent_negative_controls": 0,
            "specificity_estimated": False,
            "automatic_runtime_threshold": False,
        }
    return output


def calibrate(library, cards_dir, ledger_path, native_evaluations=None, official_root=None, native_uses_official_records=False):
    compiled = compile_references(library, ledger_path, cards_dir)
    repository = SPE.CardRepository(cards_dir)
    official_source = OfficialRecordSource(official_root) if official_root is not None else None
    samples = {sample["entry"]: sample for sample in library["samples"]}
    features = {
        (sample["entry"], feature["uid"]): feature
        for sample in library["samples"] for feature in sample.get("features") or []
    }
    native = {
        (row["identity"]["entry"], row["identity"]["uid"]): row
        for row in native_evaluations or []
        if (row.get("identity") or {}).get("uid") is not None
    }
    evaluations = []
    for reference in compiled["references"]:
        identity = reference["identity"]
        key = (identity["entry"], identity["uid"])
        sample, feature = samples[key[0]], features[key]
        record = reference["source_record"]["record"]
        resolved = repository.curves(key[0])
        source_card = Path(repository.cards_dir) / resolved["card"]
        declared_repository = DeclaredRecordRepository(repository, record, official_source)
        card_declared_repository = DeclaredRecordRepository(repository, record)
        source_raw = None
        card_evaluation = None
        card_error = None
        review_context = {
            "features": {identity["uid"]: reference["adjudication"]},
            "source_change_id": reference["adjudication"].get("source_change_id"),
            "source_export_revision": reference["adjudication"].get("source_export_revision"),
        }
        if official_source is not None:
            try:
                card_result = SPE.evaluate_feature(
                    sample, feature, card_declared_repository,
                    adjudication_context=review_context,
                )
                card_evaluation = card_result["evaluation"]
            except Exception as exc:
                card_evaluation = {"state": "calibration_execution_error", "records": []}
                card_error = {"type": type(exc).__name__, "message": str(exc)}
        try:
            source_raw = declared_repository.curves(key[0])["curves"][record]
            result = SPE.evaluate_feature(
                sample, feature, declared_repository,
                adjudication_context=review_context,
            )
            evaluation = result["evaluation"]
            error = None
        except Exception as exc:
            evaluation = {"state": "calibration_execution_error", "records": []}
            result = None
            error = {"type": type(exc).__name__, "message": str(exc)}
        raw = source_raw
        if card_evaluation is None and official_source is None:
            card_evaluation = evaluation
        card_declared_state = (card_evaluation or {}).get("state")
        exact = _exact_band_replay(feature, raw) if feature.get("feature_type") == "band" and raw else {
            "status": "not_applicable_non_band" if feature.get("feature_type") != "band" else "source_record_missing"
        }
        if feature.get("feature_type") == "band":
            saved_replay = exact
        elif feature.get("feature_type") in {"edge", "transmission_edge", "inflection"} and raw:
            saved_replay = _exact_edge_replay(feature, raw)
        else:
            saved_replay = {"status": "not_applicable_feature_type_or_missing_record"}
        integrity = reference.get("fingerprint_integrity") or _integrity(feature, source_card)
        calibration_class, position_reconciliation, base_class = _reconcile_saved_position(
            feature, evaluation, integrity, saved_replay,
        )
        all_record = native.get(key)
        all_state = (all_record or {}).get("evaluation", {}).get("state")
        scope_reference_state = evaluation.get("state") if native_uses_official_records else card_declared_state
        scope_comparison_performed = all_state is not None and scope_reference_state is not None
        official_comparison_performed = official_source is not None and card_declared_state is not None and evaluation.get("state") is not None
        row = {
            "identity": identity,
            "feature_type": feature.get("feature_type"),
            "source_record": reference["source_record"],
            "official_provenance": (source_raw or {}).get("official_provenance"),
            "calibration_class": calibration_class,
            **_validity_axes(calibration_class),
            "algorithmic_replay_class": calibration_class,
            "base_calibration_class_before_saved_fingerprint_reconciliation": base_class,
            "declared_record_state": evaluation.get("state"),
            "declared_card_record_state": card_declared_state,
            "all_record_native_state": all_state,
            "record_scope_comparison_performed": scope_comparison_performed,
            "record_scope_comparison_basis": "official_declared_record" if native_uses_official_records else "card_declared_record",
            "record_scope_changed_state": (all_state != scope_reference_state) if scope_comparison_performed else None,
            "official_samples_comparison_performed": official_comparison_performed,
            "official_samples_changed_state": (card_declared_state != evaluation.get("state")) if official_comparison_performed else None,
            "declared_card_record_evaluation": card_evaluation if official_source is not None else None,
            "declared_record_evaluation": evaluation,
            "fingerprint_integrity": integrity,
            "exact_band_replay": exact,
            "saved_fingerprint_replay": saved_replay,
            "position_reconciliation": position_reconciliation,
            "card_execution_error": card_error,
            "execution_error": error,
            "H_state": (result or {}).get("H_state", "not_independently_evaluated"),
            "verdict_changed_support": False,
            "external_validation": False,
        }
        evaluations.append(row)
    summary = {
        "schema": SCHEMA,
        "library_revision": library["version_control"]["revision"],
        "cards": len(library["samples"]),
        "features": sum(len(sample.get("features") or []) for sample in library["samples"]),
        "reference_policy": REFERENCE_POLICY,
        "reference_count": len(compiled["references"]),
        "library_checkbox_checked_feature_count": compiled["card_runtime_checked_feature_count"],
        "library_explicit_checkbox_field_count": sum(
            feature.get("feature_type") in CHECKBOX_TYPES and feature.get("fingerprint_available") is True
            for sample in library["samples"] for feature in sample.get("features") or []
        ),
        "default_checkbox_valid_feature_count": sum(
            row["card_runtime_default_checkbox_checked"] for row in compiled["references"]
        ),
        "explicit_checkbox_valid_feature_count": sum(
            row["fingerprint_available_explicit_field_checked"] for row in compiled["references"]
        ),
        "checkbox_checked_valid_feature_count": sum(
            row["fingerprint_available_checkbox_checked"] for row in compiled["references"]
        ),
        "checkbox_and_prior_reference_overlap_count": sum(
            row["fingerprint_available_checkbox_checked"] and row["prior_adjudicated_ok_reference"]
            for row in compiled["references"]
        ),
        "prior_adjudicated_reference_without_checkbox_count": sum(
            row["prior_adjudicated_ok_reference"] and not row["fingerprint_available_checkbox_checked"]
            for row in compiled["references"]
        ),
        "checkbox_only_valid_feature_count": sum(
            row["fingerprint_available_checkbox_checked"] and not row["prior_adjudicated_ok_reference"]
            for row in compiled["references"]
        ),
        "all_checkbox_checked_features_included": not compiled["context_errors"] and sum(
            row["fingerprint_available_checkbox_checked"] for row in compiled["references"]
        ) == compiled["card_runtime_checked_feature_count"],
        "checkbox_checked_status_counts": dict(sorted(collections.Counter(
            str(row["reference_status"]) for row in compiled["references"]
            if row["fingerprint_available_checkbox_checked"]
        ).items())),
        "checkbox_unchecked_or_unspecified_means_physical_absence": False,
        "expert_valid_spectral_feature_count": sum(
            row["expert_feature_validity"] == "valid_spectral_feature" for row in compiled["references"]
        ),
        "expert_valid_semantics_count": sum(
            row["expert_semantic_validity"] == "valid_expert_semantics" for row in compiled["references"]
        ),
        "semantic_validity_unresolved_count": 0,
        "all_references_have_valid_expert_semantics": True,
        "algorithmic_replay_unresolved_implies_semantic_invalid": False,
        "semantic_validity_proves_unique_H": False,
        "sentence_anchored_reference_count": sum(row["resolved_sentence_anchor"] for row in compiled["references"]),
        "adjudicated_reference_without_sentence_anchor_count": sum(not row["resolved_sentence_anchor"] for row in compiled["references"]),
        "feature_validity_unresolved_count": 0,
        "all_references_are_expert_valid_B_spectral_features": True,
        "excluded_from_calibration_count": len(compiled["exclusions"]),
        "all_features_accounted_for": len(compiled["references"]) + len(compiled["exclusions"]) == sum(
            len(sample.get("features") or []) for sample in library["samples"]
        ),
        "baseline_sha256": compiled["baseline_sha256"],
        "reference_feature_types": dict(sorted(collections.Counter(
            row["source_proposition"]["feature_type"] for row in compiled["references"]
        ).items())),
        "reference_sensors": dict(sorted(collections.Counter(
            row["source_record"]["sensor"] for row in compiled["references"]
        ).items())),
        "record_mapping_basis_counts": dict(sorted(collections.Counter(
            row["source_record"]["record_mapping_basis"] for row in compiled["references"]
        ).items())),
        "legacy_source_fields_modified": False,
        "exclusion_reasons": dict(sorted(collections.Counter(
            row["primary_reason"] for row in compiled["exclusions"]
        ).items())),
        "calibration_classes": dict(sorted(collections.Counter(row["calibration_class"] for row in evaluations).items())),
        "algorithmic_replay_unresolved_count": sum(row["algorithmic_replay_unresolved"] for row in evaluations),
        "algorithmic_replay_unresolved_implies_feature_invalid": False,
        "expert_validity_proves_H_identity_or_mechanism": False,
        "position_resolved_by_actual_saved_fingerprint_count": sum(
            row["position_reconciliation"]["resolved_by_actual_saved_fingerprint"] for row in evaluations
        ),
        "position_nominal_target_offset_above_0.02um_retained_count": sum(
            row["position_reconciliation"]["resolved_by_actual_saved_fingerprint"]
            and row["position_reconciliation"]["nominal_target_within_generic_0.02um_tolerance"] is False
            for row in evaluations
        ),
        "position_nominal_target_semantics_overwritten": False,
        "declared_record_states": dict(sorted(collections.Counter(row["declared_record_state"] for row in evaluations).items())),
        "native_uses_official_records": bool(native_uses_official_records),
        "record_scope_changed_state_count": sum(row["record_scope_changed_state"] is True for row in evaluations),
        "native_scope_comparison_missing_count": sum(not row["record_scope_comparison_performed"] for row in evaluations),
        "official_samples_changed_state_count": sum(row["official_samples_changed_state"] is True for row in evaluations),
        "official_samples_comparison_missing_count": sum(
            official_source is not None and not row["official_samples_comparison_performed"] for row in evaluations
        ),
        "adjudication_or_card_context_error_count": len(compiled["context_errors"]),
        "adjudication_or_card_context_errors": compiled["context_errors"],
        "official_source_requested": official_source is not None,
        "official_source_records_loaded": sum(bool(row["official_provenance"]) for row in evaluations),
        "official_source_missing_or_error_count": sum(not row["official_provenance"] for row in evaluations) if official_source is not None else 0,
        "fingerprint_integrity_valid_count": sum(row["fingerprint_integrity"]["all_recorded_and_hash_valid"] for row in evaluations),
        "fingerprint_integrity_error_count": sum(not row["fingerprint_integrity"]["all_recorded_and_hash_valid"] for row in evaluations),
        "exact_band_replay_states": dict(sorted(collections.Counter(
            row["exact_band_replay"]["status"] for row in evaluations
        ).items())),
        "exact_band_continuum_method_mismatch_count": sum(
            row["exact_band_replay"].get("status") == "replayed"
            and not row["exact_band_replay"].get("continuum_method_match")
            for row in evaluations
        ),
        "exact_band_incomplete_metric_comparison_count": sum(
            row["exact_band_replay"].get("status") == "replayed"
            and not row["exact_band_replay"].get("complete_metric_comparison")
            for row in evaluations
        ),
        "exact_band_replay_within_diagnostic_tolerance_count": sum(
            row["exact_band_replay"].get("status") == "replayed"
            and row["exact_band_replay"].get("within_diagnostic_numeric_tolerance")
            for row in evaluations
        ),
        "exact_band_replay_numeric_mismatch_count": sum(
            row["exact_band_replay"].get("status") == "replayed"
            and not row["exact_band_replay"].get("within_diagnostic_numeric_tolerance")
            for row in evaluations
        ),
        "exact_edge_replay_states": dict(sorted(collections.Counter(
            row["saved_fingerprint_replay"]["status"] for row in evaluations
            if row["feature_type"] in {"edge", "transmission_edge", "inflection"}
        ).items())),
        "exact_edge_replay_numeric_mismatch_count": sum(
            row["feature_type"] in {"edge", "transmission_edge", "inflection"}
            and row["saved_fingerprint_replay"].get("status") == "replayed"
            and not row["saved_fingerprint_replay"].get("within_diagnostic_numeric_tolerance")
            for row in evaluations
        ),
        "execution_error_count": sum(bool(row["execution_error"]) for row in evaluations),
        "card_execution_error_count": sum(bool(row["card_execution_error"]) for row in evaluations),
        "positive_reference_replay_not_accuracy": True,
        "independent_negative_controls": 0,
        "specificity_estimated": False,
        "accuracy_estimated": False,
        "external_validation": False,
        "verdicts_change_support": False,
        "verdicts_change_native_algorithmic_support": False,
        "expert_B_validity_is_separate_from_native_replay_support": True,
        "automatic_runtime_thresholds_invented": False,
        "main_library_modified": False,
        "writeback_eligible": False,
    }
    return {
        "schema": SCHEMA,
        "references": compiled["references"],
        "exclusions": compiled["exclusions"],
        "evaluations": evaluations,
        "profile": _profile(compiled["references"], evaluations),
        "summary": summary,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=ROOT / "sample_parse_library.json")
    parser.add_argument("--cards-dir", type=Path, default=ROOT / "sample_parse_cards_20261022" / "sample_parse_cards")
    parser.add_argument("--ledger", type=Path, default=ROOT / "parse_review_ledger.csv")
    parser.add_argument("--native-evaluations", type=Path, help="optional full-corpus native evaluations for scope comparison")
    parser.add_argument("--official-root", type=Path, default=ROOT / "usgs_splib07", help="local official splib07a root")
    parser.add_argument("--native-uses-official-records", action="store_true", help="declare that native comparison rows also use official full records")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    args = parser.parse_args()
    library = json.loads(args.library.read_text(encoding="utf-8"))
    native = json.loads(args.native_evaluations.read_text(encoding="utf-8")) if args.native_evaluations else None
    result = calibrate(
        library, args.cards_dir, args.ledger, native, official_root=args.official_root,
        native_uses_official_records=args.native_uses_official_records,
    )
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    for name in ("references", "exclusions", "evaluations", "profile", "summary"):
        (out / f"{name}.json").write_text(
            json.dumps(result[name], ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8", newline="\n",
        )
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
