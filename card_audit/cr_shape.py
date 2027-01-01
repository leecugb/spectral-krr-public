#!/usr/bin/env python3
"""CR waveform shape diagnostics for independent single-band acceptance."""
import numpy as np
from scipy.signal import find_peaks, peak_prominences

from B033_geometry import nearest
from area_endpoint_logic import continuum_removed


def cr_shape_metrics(x, y, left, right, sigma=1.0, min_prominence_ratio=0.02, adaptive_noise=False):
    li, ri = nearest(x, left), nearest(x, right)
    if not li < ri:
        raise ValueError("invalid endpoint order")
    left_index, right_index = li, ri
    cr = np.asarray(continuum_removed(x, y, li, ri))
    if sigma > 0:
        radius = max(1, int(3 * sigma))
        kernel = np.exp(-0.5 * (np.arange(-radius, radius + 1) / sigma) ** 2)
        kernel /= kernel.sum()
        cr = np.convolve(np.pad(cr, (radius, radius), mode="edge"), kernel, mode="valid")
    xs = np.asarray(x[li:ri + 1])
    minima, _ = find_peaks(-cr)
    maxima, _ = find_peaks(cr)
    depth = float(1 - cr.min())
    noise = float(np.median(np.abs(np.diff(cr, n=2)) / (0.67448975 * np.sqrt(6))) if len(cr) > 2 else 0.0)
    relative_threshold = min_prominence_ratio * abs(depth)
    if adaptive_noise:
        # Never let a global absolute floor erase a weak but coherent valley.
        # The second-difference estimate is capped because absorption curvature
        # is not noise; raw-spectrum scale-space evidence supplies the other gate.
        threshold = max(relative_threshold, min(3 * noise, 0.1 * abs(depth)))
    else:
        threshold = max(0.005, relative_threshold)
    significant_minima = []
    if len(minima):
        prominences, _, _ = peak_prominences(-cr, minima)
        significant_minima = [{"index": int(li + index), "wavelength": float(xs[index]), "cr": float(cr[index]), "prominence": float(prominences[position])} for position, index in enumerate(minima) if prominences[position] >= threshold]
    dominant_index = int(np.argmin(cr))
    left_diff = np.diff(cr[:dominant_index + 1])
    right_diff = np.diff(cr[dominant_index:])
    left_monotonic = float(np.mean(left_diff <= 0)) if len(left_diff) else 1.0
    right_monotonic = float(np.mean(right_diff >= 0)) if len(right_diff) else 1.0
    significant_maxima = [{"index": int(li + index), "wavelength": float(xs[index]), "cr": float(cr[index])} for index in maxima if index not in minima]
    if depth <= 1e-12:
        shape = "not_single_band"
    elif len(significant_minima) == 1 and 0 < dominant_index < len(cr) - 1 and left_monotonic >= 0.9 and right_monotonic >= 0.9:
        shape = "V"
    elif len(significant_minima) >= 2:
        shape = "W"
    else:
        shape = "not_single_band"
    return {"shape": shape, "significant_minima": significant_minima, "local_maxima": significant_maxima,
            "dominant_minimum": {"index": int(li + dominant_index), "wavelength": float(xs[dominant_index]), "cr": float(cr[dominant_index])},
            "left_monotonic_fraction": left_monotonic, "right_monotonic_fraction": right_monotonic,
            "noise": noise, "prominence_threshold": threshold, "threshold_mode": "adaptive_depth_noise" if adaptive_noise else "absolute_floor", "smoothing_sigma_samples": sigma}
