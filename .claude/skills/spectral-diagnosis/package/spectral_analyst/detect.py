# -*- coding: utf-8 -*-
"""全谱多带检测：重叠滑窗 CR → 局部最小 → 深度/可靠判据 → 聚类

要点（skill 规则 2/4 与 Clark §6.3 除法规则）：
- 重叠窗口（stride = window/3）：带被某窗口截断时会在相邻窗口完整出现
- 全谱数据边界 window/2 内的带剔除（带肩被数据范围截断，深度不可靠）
"""
import numpy as np


def _cr(y):
    """逐点凸包连续统（线性分段），返回 CR 谱；退化段返回原值"""
    x = np.arange(len(y), dtype=float)
    y = np.asarray(y, dtype=float)
    finite = np.isfinite(y)
    if finite.sum() < 3:
        return np.ones_like(y)
    pts = sorted(zip(x[finite], y[finite]))
    # 上凸壳（Andrew 单调链）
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
    """重叠滑窗检测吸收带。

    返回 [{'center': µm, 'depth': CR深度, 'width': µm, 'reliable': bool}, ...]
    """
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
        # 窗口边缘：该带会在相邻窗口完整出现，跳过
        if j == 0 or j == len(seg) - 1:
            continue
        gi = lo + j
        # 数据边界 window/2 内：带肩被数据范围截断
        if (wl[gi] - wl_min < window / 2) or (wl_max - wl[gi] < window / 2):
            continue
        half = np.where(cr <= cr[j] + depth / 2)[0]
        width = float(wl[lo + half[-1]] - wl[lo + half[0]]) if len(half) else np.nan
        # 不对称度：左/右半宽比（<1 左陡右缓）
        asym = np.nan
        if len(half) and half[0] < j < half[-1]:
            lw = wl[lo + j] - wl[lo + half[0]]
            rw = wl[lo + half[-1]] - wl[lo + j]
            asym = float(lw / rw) if rw > 0 else np.nan
        cands.append((float(wl[gi]), float(depth), width, asym))

    # 聚类：中心 0.015µm 内合并，取最深
    cands.sort()
    merged = []
    for c, d, w, a in cands:
        if merged and abs(c - merged[-1][0]) < 0.015:
            if d > merged[-1][1]:
                merged[-1] = (c, d, w, a)
        else:
            merged.append((c, d, w, a))
    # 邻带抑制：中心距 < 0.04µm 视为同一带的侧翼分裂，保留最深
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
