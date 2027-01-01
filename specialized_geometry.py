#!/usr/bin/env python3
"""Shared contiguous-window adapter for specialized reasoning evaluators."""
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "skills" / "spectral-features"))
import analyze as A


def finite_center(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def anchored_contiguous(x, y, input_qa, target, depth_floor, half_window=0.025, center_tolerance=0.02):
    local = max(0.03, half_window)
    left, right = target - local, target + local
    segment = A.contiguous_segment(input_qa, left, right) if x else None
    if segment is None:
        if not x or x[0] > left or x[-1] < right:
            status = "not_testable_no_spectrum_coverage"
        elif input_qa.get("channel_gap_count"):
            status = "not_testable_channel_gap"
        else:
            status = "not_testable_contiguous_interval"
        return {
            "type": "band", "requested_center": target, "center": None, "raw_band_pos": None,
            "endpoints": [], "depth": 0.0, "width": 0.0, "status": status,
            "geometry_status_before_noise": status, "position_compatible": False,
            "diagnostic_availability": status, "contiguous_segment": None,
            "raw_at_endpoint": None, "cr_at_endpoint": None,
        }
    points = [(a, b) for a, b in zip(x, y) if segment["left"] <= a <= segment["right"]]
    sx = [point[0] for point in points]
    sy = [point[1] for point in points]
    result = A.anchored_band(sx, sy, target, depth_floor, half_window=half_window, center_tolerance=center_tolerance)
    result["diagnostic_availability"] = "applicable"
    result["contiguous_segment"] = segment
    return result
