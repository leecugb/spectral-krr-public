#!/usr/bin/env python3
"""Shared availability semantics for fingerprint endpoint toggles."""


def fingerprint_available(feature, handle=None):
    if "fingerprint_available" in feature:
        return bool(feature["fingerprint_available"])
    fingerprint = feature.get("spectral_fingerprint") or {}
    if fingerprint.get("status") == "unavailable" and fingerprint.get("reason") == "disabled_by_user":
        return False
    if handle is not None:
        return True
    return fingerprint.get("status") == "recorded" and bool(fingerprint.get("parts"))


def set_fingerprint_available(feature, enabled):
    """Update only availability/status state; vectors are recomputed downstream."""
    enabled = bool(enabled)
    if enabled:
        feature["fingerprint_available"] = True
        feature["status"] = feature.pop("disabled_from_status", feature.get("status") or "geometry_unresolved")
        if "disabled_from_computed_semantic" in feature:
            feature["computed_semantic"] = feature.pop("disabled_from_computed_semantic")
    else:
        if "disabled_from_status" not in feature:
            feature["disabled_from_status"] = feature.get("status") or "geometry_unresolved"
        if "disabled_from_computed_semantic" not in feature:
            feature["disabled_from_computed_semantic"] = feature.get("computed_semantic") or "geometry_unresolved"
        feature["fingerprint_available"] = False
        feature["status"] = "geometry_unresolved"
        feature["vector"] = {}
    return feature
