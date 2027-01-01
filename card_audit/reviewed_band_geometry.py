#!/usr/bin/env python3
"""Deterministic acceptance and computation for human-reviewed band endpoints."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from endpoint_selection import evaluate_band_endpoints


def compute_reviewed_band_geometry(features, endpoints, x, y):
    """Return official-grid vectors after own-band CR acceptance checks.

    Reviewed endpoints are authoritative inputs. Overlap alone is not an error:
    relatively independent bands, shoulders, and coupled features may overlap.
    The CR minimum must remain with the feature's own stated band, while raw
    minima are auxiliary evidence rather than a requirement to match old data.
    """
    vectors = {}
    checks = {}
    for uid, (left, right) in endpoints.items():
        feature = features[uid]
        old = feature.get("vector") or {}
        if feature.get("feature_type") != "band" or feature.get("status") != "ok":
            raise ValueError(f"reviewed endpoint repair requires an existing ok band: {uid}")
        other_centers = [f["wavelength"] for f in features.values()
                         if f["uid"] != uid and f.get("feature_type") == "band"
                         and isinstance(f.get("wavelength"), (int, float)) and left < f["wavelength"] < right]
        vector, issues = evaluate_band_endpoints(feature, features.values(), left, right, x, y)
        if issues:
            raise ValueError(f"reviewed endpoint acceptance failed on {uid}: {'; '.join(issues)}")
        vectors[uid] = vector
        checks[uid] = {
            "reviewed_endpoints": [left, right],
            "quoted_center_inside": True,
            "other_stated_centers_inside": other_centers,
            "overlap_allowed": True,
            "raw_minimum_matches_previous_local_band_pos": abs(vector["raw_band_pos"] - old.get("raw_band_pos", old.get("band_pos", vector["raw_band_pos"]))) <= 1e-6,
            "cr_minimum_within_0.02_of_raw": abs(vector["cr_band_pos"] - vector["raw_band_pos"]) <= 0.02,
            "positive_depth": vector["depth"] > 0,
            "cr_minimum_at_endpoint": vector["cr_at_endpoint"],
            "raw_minimum_at_endpoint_auxiliary_only": vector["raw_at_endpoint"],
            "official_band_pos": vector["band_pos"],
            "official_cr_band_pos": vector["cr_band_pos"],
            "official_raw_band_pos": vector["raw_band_pos"],
            "official_depth": vector["depth"],
            "official_width": vector["width"],
            "issues": issues,
        }
    return vectors, checks
