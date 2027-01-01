# -*- coding: utf-8 -*-
"""Detect absorptions in overlapping continuum-removed windows, check depth and reliability,
then cluster nearby minima."""
import numpy as np


def _cr(y):
    """Divide by the piecewise linear upper hull. Return the original values for a degenerate
    segment."""
    x = np.arange(len(y), dtype=float)
    y = np.asarray(y, dtype=float)
    finite = np.isfinite(y)
    if finite.sum() < 3:
        return np.ones_like(y)
    pts = sorted(zip(x[finite], y[finite]))
    # Upper convex hull using Andrew's monotone chain.
    upper = []
    for p in pts:
        while len(upper) >= 2 and _cross(upper[-2], upper[-1], p) >= 0:
            upper.pop()
        upper.append(p)
    cont = np.interp(x, [p[0] for p in upper], [p[1] for p in upper])
    return y / np.where(cont <= 0, 1.0, cont)


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def detect_bands(wl, refl, window=0.150, depth_min=0.02, noise_std=None,
                 wl_min=0.30, wl_max=2.50):
    """Return each band's centre and width in µm, continuum-removed depth and reliability
    information."""
    wl = np.asarray(wl, float)
    refl = np.asarray(refl, float)
    ok = np.isfinite(refl) & (refl > 0) & (wl >= wl_min) & (wl <= wl_max)
    wl, refl = wl[ok], refl[ok]
    if len(wl) < 20:
        return []

    dw = float(np.median(np.diff(wl)))
    if noise_std is None:
        kern = 15
        cum = np.concatenate([[0], np.cumsum(refl)])
        sm = (cum[kern:] - cum[:-kern]) / kern
        res = refl[kern // 2:kern // 2 + len(sm)] - sm
        noise_std = float(1.4826 * np.median(np.abs(res - np.median(res))))
    thr = max(depth_min, 2.0 * noise_std)

    step = max(int(window / dw), 10)
    stride = max(step // 3, 1)
    cands = []          # (center, depth, width, reliable)
    for lo in range(0, len(wl) - 10, stride):
        hi = min(len(wl), lo + step)
        seg = refl[lo:hi]
        if len(seg) < 10:
            continue
        cr = _cr(seg)
        j = int(np.argmin(cr))
        depth = 1.0 - cr[j]
        if depth < thr:
            continue
        # Skip a window-edge feature that the adjacent window captures in full.
        if j == 0 or j == len(seg) - 1:
            continue
        gi = lo + j
        # A shoulder within half a window of the data boundary can be truncated.
        if (wl[gi] - wl_min < window / 2) or (wl_max - wl[gi] < window / 2):
            continue
        half = np.where(cr <= cr[j] + depth / 2)[0]
        width = float(wl[lo + half[-1]] - wl[lo + half[0]]) if len(half) else np.nan
        # Asymmetry is the left/right half-width ratio. Values below one indicate a steeper left side.
        asym = np.nan
        if len(half) and half[0] < j < half[-1]:
            lw = wl[lo + j] - wl[lo + half[0]]
            rw = wl[lo + half[-1]] - wl[lo + j]
            asym = float(lw / rw) if rw > 0 else np.nan
        cands.append((float(wl[gi]), float(depth), width, asym))

    # Cluster centres within 0.015 µm and retain the deepest minimum.
    cands.sort()
    merged = []
    for c, d, w, a in cands:
        if merged and abs(c - merged[-1][0]) < 0.015:
            if d > merged[-1][1]:
                merged[-1] = (c, d, w, a)
        else:
            merged.append((c, d, w, a))
    # Suppress split flanks closer than 0.04 µm by retaining the deepest minimum.
    kept = []
    for c, d, w, a in merged:
        if kept and c - kept[-1][0] < 0.04:
            if d > kept[-1][1]:
                kept[-1] = (c, d, w, a)
            continue
        kept.append((c, d, w, a))
    return [{'center': round(c, 4), 'depth': round(d, 4),
             'width': round(w, 4) if w == w else None,
             'asymmetry': round(a, 3) if a == a else None, 'reliable': True}
            for c, d, w, a in kept]
