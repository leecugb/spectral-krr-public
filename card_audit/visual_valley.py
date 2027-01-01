#!/usr/bin/env python3
"""Multiscale raw-spectrum valley and boundary evidence for visual endpoint review.

Reflectance minima support independent absorption centers; reflectance maxima and
multiscale curvature changes support boundaries. Shoulder existence is instead
defined by CR peak-valley morphology, never by a mandatory raw minimum.
"""
import numpy as np
from scipy.signal import find_peaks, peak_prominences

from B033_geometry import nearest


def _smooth_wavelength(x, y, sigma_samples):
    if sigma_samples <= 0:
        return np.asarray(y, dtype=float).copy()
    x_array = np.asarray(x, dtype=float)
    y_array = np.asarray(y, dtype=float)
    step = float(np.median(np.diff(x_array)))
    sigma = sigma_samples * step
    radius = max(1, int(np.ceil(4 * sigma_samples)))
    smoothed = np.empty_like(y_array)
    for index in range(len(x_array)):
        start, end = max(0, index - radius), min(len(x_array), index + radius + 1)
        distances = x_array[start:end] - x_array[index]
        weights = np.exp(-0.5 * (distances / sigma) ** 2)
        smoothed[index] = float(np.sum(weights * y_array[start:end]) / np.sum(weights))
    return smoothed


def _robust_noise(values):
    median = float(np.median(values))
    return float(np.median(np.abs(values - median)) / 0.6744897501960817)


class VisualValleyModel:
    """Scale-space extrema with noise-scaled, distance-decayed support."""

    def __init__(self, x, y, scales=(0.0, 1.0, 2.0, 4.0), weights=(0.5, 1.0, 0.75, 0.5)):
        if len(x) != len(y) or len(x) < 5:
            raise ValueError("visual valley analysis requires a matched spectrum")
        self.x = np.asarray(x, dtype=float)
        self.y = np.asarray(y, dtype=float)
        self.scales = tuple(scales)
        residual = self.y - _smooth_wavelength(self.x, self.y, 1.0)
        self.noise = max(_robust_noise(residual), 1e-8)
        size = len(self.x)
        self.boundary_support = np.zeros(size)
        self.inflection_support = np.zeros(size)
        self.center_support = np.zeros(size)
        self.boundary_scale_support = {}
        self.inflection_scale_support = {}
        self.center_scale_support = {}
        indices = np.arange(size)
        for sigma, weight in zip(scales, weights):
            smoothed = _smooth_wavelength(self.x, self.y, sigma)
            for target, store, sign in ((self.boundary_support, self.boundary_scale_support, 1.0),
                                        (self.center_support, self.center_scale_support, -1.0)):
                extrema, _ = find_peaks(sign * smoothed)
                support = np.zeros(size)
                if len(extrema):
                    prominences, _, _ = peak_prominences(sign * smoothed, extrema)
                    strength = weight * np.minimum(1.0, prominences / (3 * self.noise))
                    distances = np.abs(indices[:, None] - extrema[None, :])
                    support = np.max(strength[None, :] / (1 + distances), axis=1)
                target[:] = np.maximum(target, support)
                store[float(sigma)] = support
            inflection = np.zeros(size)
            if sigma > 0:
                first = np.gradient(smoothed, self.x)
                second = np.gradient(first, self.x)
                changes = np.where(second[:-1] * second[1:] < 0)[0] + 1
                margin = int(np.ceil(4 * sigma)) + 5  # Include derivative and prominence-window edges
                crossings = np.asarray([index - 1 if abs(second[index - 1]) < abs(second[index]) else index
                                        for index in changes if margin <= index < size - margin], dtype=int)
                if len(crossings):
                    curvature_noise = max(_robust_noise(second), 1e-8)
                    prominence = np.asarray([np.max(np.abs(second[max(0, index - 2):min(size, index + 3)]))
                                             for index in crossings])
                    strength = weight * np.minimum(1.0, prominence / (5 * curvature_noise))
                    strength = np.where(prominence >= max(curvature_noise, 1e-12), strength, 0.0)
                    distances = np.abs(indices[:, None] - crossings[None, :])
                    inflection = np.max(strength[None, :] / (1 + distances), axis=1)
            self.inflection_support[:] = np.maximum(self.inflection_support, inflection)
            self.inflection_scale_support[float(sigma)] = inflection

    def _metrics_at(self, wavelength, kind):
        index = nearest(self.x, wavelength)
        scales = self.boundary_scale_support if kind == "boundary" else self.center_scale_support
        values = self.boundary_support if kind == "boundary" else self.center_support
        result = {"support": float(values[index]),
                  "scale_support": {str(sigma): float(values_at[index]) for sigma, values_at in scales.items()}}
        if kind == "boundary":
            result["peak_support"] = result["support"]
            result["inflection_support"] = float(self.inflection_support[index])
            result["inflection_scale_support"] = {str(sigma): float(values_at[index]) for sigma, values_at in self.inflection_scale_support.items()}
            result["support"] = max(result["peak_support"], result["inflection_support"])
        return result

    def center_metrics(self, center):
        return self._metrics_at(center, "center")

    def interval_metrics(self, center, left, right, weak_threshold=0.15):
        left_metrics = self._metrics_at(left, "boundary")
        right_metrics = self._metrics_at(right, "boundary")
        center_metrics = self._metrics_at(center, "center")
        pair_support = min(left_metrics["support"], right_metrics["support"])
        peak_support = min(left_metrics["peak_support"], right_metrics["peak_support"])
        inflection_support = min(left_metrics["inflection_support"], right_metrics["inflection_support"])
        boundary_channel = "none" if peak_support == 0 and inflection_support == 0 else "peak" if peak_support >= inflection_support else "inflection"
        persistent_scales = sum(value >= 0.3 for value in center_metrics["scale_support"].values())
        morphology = "persistent_valley" if persistent_scales >= 2 else "weak_valley" if center_metrics["support"] >= weak_threshold else "shoulder_or_unresolved"
        return {"left": left_metrics, "right": right_metrics, "center": center_metrics,
                "boundary_support": pair_support, "peak_boundary_support": peak_support,
                "inflection_boundary_support": inflection_support, "boundary_channel": boundary_channel,
                "center_support": center_metrics["support"],
                "center_persistent_scales": persistent_scales, "morphology": morphology,
                "noise": self.noise}
