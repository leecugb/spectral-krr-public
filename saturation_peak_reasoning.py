#!/usr/bin/env python3
"""Typed absorption-saturation–reflectance-peak mechanism contracts.

The contract combines an absorption-band observation, a short-wavelength
absorption-saturation observation and a reflectance-peak observation. It never
uses an absorption minimum as a peak, infers detector saturation or converts
positional compatibility into causal or mineralogical confirmation.
"""
import math

import diagnostic_decision as DD

SCHEMA = "absorption-saturation-reflectance-peak/1.0"
OBSERVATION_PREFIX = "saturation_peak:"


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _number(value):
    if isinstance(value, dict):
        value = value.get("position_um", value.get("value"))
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _paired_interval(value):
    return (
        isinstance(value, list) and len(value) == 2
        and all(_finite(item) for item in value) and value[0] < value[1]
    )


def validate_saturation_peak_contracts(rule):
    configured = rule.get("saturation_peak_contracts")
    contracts = [] if configured is None else configured
    if not isinstance(contracts, list):
        raise ValueError(f"{rule['id']}: saturation_peak_contracts must be a list")
    seen = set()
    for contract in contracts:
        if not isinstance(contract, dict):
            raise ValueError(f"{rule['id']}: each saturation-peak contract must be an object")
        missing = {"id", "absorption_uid", "saturation_uid", "peak_uid"} - contract.keys()
        if missing:
            raise ValueError(f"{rule['id']}: incomplete saturation-peak contract {sorted(missing)}")
        if not contract["id"] or contract["id"] in seen:
            raise ValueError(f"{rule['id']}: saturation-peak IDs must be nonempty and unique")
        seen.add(contract["id"])
        uids = [contract["absorption_uid"], contract["saturation_uid"], contract["peak_uid"]]
        if len(set(uids)) != 3 or not all(isinstance(uid, str) and uid for uid in uids):
            raise ValueError(f"{rule['id']}/{contract['id']}: absorption, saturation and peak UIDs must be distinct")
        if contract["absorption_uid"] not in rule["required_uids"]:
            raise ValueError(f"{rule['id']}/{contract['id']}: absorption must be a required rule member")
        if contract["saturation_uid"] in rule["required_uids"] or contract["peak_uid"] in rule["required_uids"]:
            raise ValueError(f"{rule['id']}/{contract['id']}: saturation and peak use typed observations, not duplicate FM stages")
        reference = contract.get("reference_peak_position_um")
        tolerance = contract.get("peak_position_tolerance_um")
        if (reference is None) != (tolerance is None):
            raise ValueError(f"{rule['id']}/{contract['id']}: reference peak and tolerance must be paired")
        if reference is not None and (not _finite(reference) or not _finite(tolerance) or tolerance <= 0):
            raise ValueError(f"{rule['id']}/{contract['id']}: invalid peak reference or tolerance")
        absorption_range = contract.get("absorption_position_range_um")
        if absorption_range is not None and not _paired_interval(absorption_range):
            raise ValueError(f"{rule['id']}/{contract['id']}: invalid absorption position range")
    return contracts


def saturation_peak_stages(rule):
    return [
        {
            "observation": OBSERVATION_PREFIX + contract["id"],
            "required": True,
            "role": "required_absorption_saturation_peak_mechanism",
            "source": rule["source"],
        }
        for contract in rule.get("saturation_peak_contracts") or []
    ]


def _typed(observations, uid):
    value = observations.get(uid)
    return value if isinstance(value, dict) else {"state": "evidence_missing"}


def evaluate_contract(contract, record, observations, typed_observations=None):
    typed_observations = typed_observations if isinstance(typed_observations, dict) else {}
    absorption = observations.get(f"fingerprint:{contract['absorption_uid']}") or {"state": "evidence_missing"}
    absorption_measurement = _typed(typed_observations, contract["absorption_uid"])
    saturation = _typed(typed_observations, contract["saturation_uid"])
    peak = _typed(typed_observations, contract["peak_uid"])
    peak_position = _number(peak.get("position_um"))
    absorption_position = _number(absorption_measurement.get("position_um"))
    checks = {
        "absorption": absorption,
        "absorption_position_measurement": absorption_measurement,
        "absorption_position_source": "same_record_typed_measurement_not_FM_nominal_position",
        "saturation": saturation,
        "peak": peak,
        "peak_position_um": peak_position,
        "absorption_position_um": absorption_position,
        "mixed_raw_CR_geometry_requires_review": (
            absorption_measurement.get("geometry") is not None and peak.get("geometry") is not None
            and absorption_measurement.get("geometry") != peak.get("geometry")
        ),
        "absorption_saturation_not_detector_saturation": True,
        "peak_is_not_absorption_minimum": True,
        "mechanism_causality_proven": False,
        "mineral_attribution_proven": False,
        "physical_absence_proven": False,
        "writeback_eligible": False,
    }
    missing = []
    violated = []
    for name, observation in (("absorption", absorption), ("saturation", saturation), ("peak", peak)):
        state = observation.get("state", "evidence_missing")
        if state == "violated":
            violated.append(f"{name}_observation")
        elif state != "satisfied":
            missing.append(f"{name}_observation")
    if saturation.get("state") == "satisfied" and (
        saturation.get("saturation_kind") != "absorption" or saturation.get("direction") != "short_wavelength"
    ):
        violated.append("saturation_type_or_direction")
    if peak.get("feature_type") not in {"peak", "reflectance_peak"}:
        if peak.get("feature_type") is None:
            missing.append("typed_reflectance_peak_geometry")
        else:
            violated.append("peak_observation_type")
    if absorption_measurement.get("feature_type") not in {None, "band", "absorption_band"}:
        violated.append("absorption_observation_type")
    if peak_position is None:
        missing.append("peak_position")
    if absorption_position is None:
        missing.append("absorption_position")
    reference = contract.get("reference_peak_position_um")
    if reference is not None and peak_position is not None:
        offset = peak_position - reference
        checks["peak_position_offset_um"] = offset
        if abs(offset) > contract["peak_position_tolerance_um"]:
            violated.append("peak_position_tolerance")
    absorption_range = contract.get("absorption_position_range_um")
    if absorption_range is not None and absorption_position is not None and not absorption_range[0] <= absorption_position <= absorption_range[1]:
        violated.append("absorption_position_range")
    if violated:
        state, reason = "violated", "+".join(violated)
    elif missing:
        state, reason = "evidence_missing", "+".join(missing)
    else:
        state, reason = "satisfied", "typed_absorption_saturation_and_reflectance_peak_satisfied"
    return DD.observation(
        state,
        schema=SCHEMA,
        mechanism_id=contract["id"],
        record=record,
        reason=reason,
        same_record_required=True,
        H_state="candidate_not_independently_confirmed",
        **checks,
    )


def saturation_peak_observations(rule, record, observations, typed_observations=None):
    return {
        OBSERVATION_PREFIX + contract["id"]: evaluate_contract(contract, record, observations, typed_observations)
        for contract in rule.get("saturation_peak_contracts") or []
    }
