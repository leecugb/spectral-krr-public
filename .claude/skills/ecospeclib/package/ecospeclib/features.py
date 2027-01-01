"""Spectral feature-extraction utilities."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class AbsorptionFeature:
    """Full description of one absorption band."""

    center: float          # sub-pixel minimum (quadratic vertex), x unit
    discrete: float        # discrete sampled minimum, x unit
    correction: float      # center - discrete (sub-pixel shift)
    n_points: int          # samples inside the window
    sampling: float        # median dx inside the window (precision indicator)
    vertex_used: bool      # False when the vertex was rejected / unavailable
    continuum: bool = False  # True when computed on the continuum-removed spectrum
    depth: float = 0.0     # 1 - min(y/hull), only meaningful when continuum=True
    edge_pinned: bool = False  # discrete min sits within 2 samples of a valid edge

    @property
    def reliable(self) -> bool:
        """Heuristic quality flag.

        Requires: vertex fit used, sub-pixel shift well below one sampling
        interval, and the discrete minimum not pinned against a valid edge
        (edge pinning means the true band minimum may lie OUTSIDE the valid
        range — e.g. a weak band drifting to the boundary, SMR-13.e @2269).
        """
        return (self.vertex_used
                and abs(self.correction) < self.sampling
                and not self.edge_pinned)


def absorption_feature(wavelength, reflectance, lo: float = 2.18, hi: float = 2.50,
                       valid: tuple[float, float] = (2.15, 2.35),
                       continuum: bool = False,
                       smooth: int | None = None) -> AbsorptionFeature:
    """Sub-pixel absorption-band centre.

    Pipeline:
      ① truncate to [lo, hi] (reflectance > 0)
      ② continuum removal (upper convex hull) — only when continuum=True
      ③ discrete minimum searched ONLY inside the `valid` band range
      ④ parabola through min±1 → vertex, accepted when inside `valid`

    continuum=True is recommended for new analyses (suppresses baseline
    slope and fills `.depth`); with it, [lo, hi] must span the band
    SHOULDERS because the hull pins at the window edges (e.g. (2.0, 2.5)
    for the 2200 nm band, not (2.18, 2.50)).

    continuum=False (default) skips step ② and reproduces the raw-spectrum
    values of the Erlongnan reference (wv2200 proxy) — keep this mode
    for any comparison with those numbers. NEVER mix the two modes in one
    calibration: CR centres run systematically ~0.5 nm blue.

    Returns x-unit values (microns for splib07); NaN feature when the
    window has < 3 samples or no sample falls inside `valid`.
    """
    # ① truncate
    x = np.asarray(wavelength, dtype=float)
    y = np.asarray(reflectance, dtype=float)
    mask = (y > 0) & (x >= lo) & (x <= hi)
    xx, yy = x[mask], y[mask]
    if xx.size < 3:
        return AbsorptionFeature(float('nan'), float('nan'), float('nan'),
                                 int(xx.size), float('nan'), False, continuum)

    sampling = float(np.median(np.diff(xx))) if xx.size > 1 else float('nan')

    # ② optional continuum removal
    depth = 0.0
    if continuum:
        _, yy = continuum_removal(xx, yy, smooth=smooth)
        finite = np.isfinite(yy)
        if not finite.any():
            return AbsorptionFeature(float('nan'), float('nan'), float('nan'),
                                     int(xx.size), sampling, False, continuum)
        xx, yy = xx[finite], yy[finite]
        if xx.size < 3:
            return AbsorptionFeature(float('nan'), float('nan'), float('nan'),
                                     int(xx.size), sampling, False, continuum)
        depth = float(1.0 - np.min(yy))

    # ③ discrete minimum inside the valid band range
    in_valid = (xx > valid[0]) & (xx < valid[1])
    if not in_valid.any():
        return AbsorptionFeature(float('nan'), float('nan'), float('nan'),
                                 int(xx.size), sampling, False, continuum, depth)
    i = int(np.flatnonzero(in_valid)[np.argmin(yy[in_valid])])
    discrete = float(xx[i])
    # A minimum within 2 sampling intervals of a valid edge may really belong
    # to a band OUTSIDE the range (weak-band edge drift, cf. SMR-13.e).
    edge_pinned = bool(min(xx[i] - valid[0], valid[1] - xx[i]) < 2 * sampling)
    if i == 0 or i == xx.size - 1:
        return AbsorptionFeature(discrete, discrete, 0.0, int(xx.size),
                                 sampling, False, continuum, depth, edge_pinned)

    # ④ 3-point parabola (exactly determined — closed form; equivalent to
    # np.polyfit on 3 points but ~40x faster, which matters for batch mining)
    x0, x1, x2 = xx[i - 1], xx[i], xx[i + 1]
    y0, y1, y2 = yy[i - 1], yy[i], yy[i + 1]
    d1 = (y1 - y0) / (x1 - x0)
    d2 = (y2 - y1) / (x2 - x1)
    a = (d2 - d1) / (x2 - x0)
    if a != 0:
        b = d1 - a * (x0 + x1)
        vertex = float(-b / (2 * a))
        if valid[0] < vertex < valid[1]:
            return AbsorptionFeature(vertex, discrete, vertex - discrete,
                                     int(xx.size), sampling, True,
                                     continuum, depth, edge_pinned)
    return AbsorptionFeature(discrete, discrete, 0.0, int(xx.size),
                             sampling, False, continuum, depth, edge_pinned)


def absorption_center(wavelength, reflectance, lo: float = 2.18, hi: float = 2.50,
                      valid: tuple[float, float] = (2.15, 2.35),
                      continuum: bool = False,
                      smooth: int | None = None) -> float:
    """Scalar shortcut for absorption_feature(...).center."""
    return absorption_feature(wavelength, reflectance, lo, hi, valid,
                              continuum=continuum, smooth=smooth).center


def butter_lowpass(y, order: int = 7, cutoff: float = 0.2) -> np.ndarray:
    """Zero-phase Butterworth low-pass filter."""
    from scipy import signal
    b, a = signal.butter(order, cutoff, 'lowpass')
    return signal.filtfilt(b, a, y)


def continuum_removal(x, y, smooth: int | None = None):
    """Convex-hull continuum removal. Returns (x, y / hull).

    `smooth`: optional odd Savitzky-Golay window (samples) applied to y
    before hull building. Recommended for densely sampled spectra
    (NIC4/ASDNG ~1 nm) where the raw hull chases plateau noise; the hull is
    built on the smoothed curve but the division uses the ORIGINAL y, so
    removed values may slightly exceed 1 where positive noise spikes sit
    above the smoothed hull. With smooth=None the classic invariant
    (hull >= y, removed <= 1) holds exactly.
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    order = np.argsort(x)
    xs, ys = x[order], y[order]

    y_hull_src = ys
    if smooth and smooth >= 3:
        from scipy.signal import savgol_filter
        win = min(smooth | 1, len(ys) // 2 * 2 - 1)  # odd, <= len
        if win >= 3:
            y_hull_src = savgol_filter(ys, win, 2)

    hull_idx = [0]
    for i in range(1, len(xs)):
        while len(hull_idx) >= 2:
            i1, i2 = hull_idx[-2], hull_idx[-1]
            # Upper hull (continuum sits on the peaks): a counter-clockwise
            # turn (cross >= 0) means i2 dips below the chord — pop it.
            cross = ((xs[i2] - xs[i1]) * (y_hull_src[i] - y_hull_src[i1])
                     - (y_hull_src[i2] - y_hull_src[i1]) * (xs[i] - xs[i1]))
            if cross >= 0:
                hull_idx.pop()
            else:
                break
        hull_idx.append(i)
    hull = np.interp(xs, xs[hull_idx], y_hull_src[hull_idx])
    with np.errstate(divide='ignore', invalid='ignore'):
        removed = ys / hull
    return xs, removed


def absorption_depth(wavelength, reflectance, lo: float = 2.18, hi: float = 2.35,
                     valid: tuple[float, float] = (2.15, 2.35),
                     hull_lo: float = 2.0, hull_hi: float = 2.5,
                     smooth: int | None = None) -> tuple[float, float]:
    """Continuum-removed band depth (dep2200 style).

    The hull is built on the WIDE window [hull_lo, hull_hi] (must span the
    band shoulders), while center and depth = 1 - min(y / hull) are measured
    inside the FEATURE window [lo, hi]. Note: CR-based centres are
    systematically ~0.5 nm blue of raw-spectrum centres — never mix the two
    in one calibration.
    """
    x = np.asarray(wavelength, dtype=float)
    y = np.asarray(reflectance, dtype=float)
    hm = (y > 0) & (x >= hull_lo) & (x <= hull_hi)
    xh, yh = x[hm], y[hm]
    if xh.size < 3:
        return float('nan'), float('nan')
    xs, cr = continuum_removal(xh, yh, smooth=smooth)
    fm = np.isfinite(cr) & (xs >= lo) & (xs <= hi)
    if not fm.any():
        return float('nan'), float('nan')
    center = absorption_feature(xs[fm], cr[fm], lo, hi, valid).center
    return center, float(1.0 - np.nanmin(cr[fm]))
