# -*- coding: utf-8 -*-
"""真值库样本级相似度检索（LOO-kNN 通道）。

与 explain.rank_candidates 的关系：后者逐带独立打分再按组累加，偏向"带位常见的组"；
本通道直接比较**特征组合**——查询带位集合与库中每个样本的带位集合的加权覆盖 F1。

实测（rev 1103 真值库、留一法剔除自身，evaluate_knn_truth.py）：
  top-1 命中任一真值组 39.7%、top-3 组级召回 47.6%，
  优于 rank_candidates 的 31.1% / 38.2%（同一真值集、同一指标口径）。

**防泄漏**：做库内自评时必须传 `exclude=<查询样本 entry>`，否则等于自己找自己。
对新光谱（不在库中）无需排除。

所有输出都是候选，不替代专家裁定。
"""
from __future__ import annotations

from .semantic_features import modifier_scores

INDEXABLE = {'band', 'edge', 'peak', 'downturn', 'upturn', 'inflection'}
MOD_CANDIDATES = ('broad', 'narrow', 'strong', 'weak', 'sharp', 'symmetrical')


def usable(f) -> bool:
    """可作为带位证据的特征：ok、未剔除、正诊断、离散带位、可索引类型。"""
    return (f.get('status') == 'ok' and not f.get('excluded')
            and f.get('polarity') != 'absent'
            and f.get('value_kind', 'discrete') == 'discrete'
            and f.get('feature_type', 'band') in INDEXABLE)


def sample_vector(features) -> list:
    """library 样本 → [(center, weight, ftype, width, modifiers)]（真值几何 + 专家语义）。"""
    out = []
    for f in features:
        if not usable(f):
            continue
        v = f.get('vector') or {}
        c = (v.get('cr_band_pos') or v.get('band_pos') or v.get('center')
             or f.get('wavelength'))
        if c is None:
            continue
        d = v.get('cr_depth') or v.get('depth') or 0.02
        out.append((c, max(0.005, min(1.0, d)),
                    f.get('feature_type') or 'band',
                    v.get('width'),
                    tuple(f.get('modifiers') or ())))
    return out


def query_modifiers(width, depth):
    """由可计算几何生成修饰词候选（modifier_scores ≥0.7）。

    新谱没有专家修饰词，用校准阈值把 宽度/深度 映射到专家语义空间；
    证据不足的项由 _combine 自动降分，不会误报。
    """
    scores = modifier_scores({'width': width, 'depth': depth}, list(MOD_CANDIDATES))
    return tuple(m for m, d in scores.items() if (d['score'] or 0) >= 0.7)


def bands_vector(bands, mode='semantic') -> list:
    """与 rank_candidates 相同的 bands 输入 → 增强向量（含生成的修饰词候选）。"""
    out = []
    for b in bands:
        c = b.get('center')
        if c is None:
            continue
        d = b.get('depth') or 0.02
        w = max(0.005, min(1.0, d))
        width = b.get('width')
        mods = b.get('modifiers')
        if mods is None:
            mods = query_modifiers(width, w) if mode == 'semantic' else ()
        out.append((c, w, b.get('feature_type') or 'band', width, tuple(mods)))
    return out


def coverage(q, s, tol: float, mode='semantic') -> float:
    """q 在 s 中的加权覆盖率。

    pos      ：仅带位（v0.3.0 行为）
    geom     ：带位 × 带型一致性(×0.65 if 不同) × 宽度一致性(exp(-Δw/max))
    semantic ：geom + 修饰词集合交集加分（1 + 0.15·Jaccard）
    """
    total = sum(w for _, w, *_ in q)
    if not total or not s:
        return 0.0
    import math
    matched = 0.0
    for c, w, ftype, width, mods in q:
        best = 0.0
        for sc, _sw, stype, swidth, smods in s:
            d = abs(c - sc)
            if d > tol:
                continue
            score = 1 - d / tol
            if mode != 'pos':
                if ftype != stype:
                    score *= 0.65
                if width and swidth:
                    score *= math.exp(-abs(width - swidth) / max(width, swidth, 0.02))
                if mode == 'semantic' and mods and smods:
                    inter = len(set(mods) & set(smods))
                    if inter:
                        score *= 1 + 0.15 * inter / len(set(mods) | set(smods))
            best = max(best, score)
        matched += w * best
    return matched / total


def rank_similar(bands, samples, tol: float = 0.02, exclude=None, topn: int = 5,
                 mode: str = 'semantic'):
    """样本级相似度排序（按组聚合，取组内最佳匹配样本）。

    bands   : [{'center', 'depth', 'width', 'feature_type'?, 'modifiers'?}]，
              与 rank_candidates 同输入；未给修饰词时按可计算几何生成候选
    samples : sample_parse_library.json 的 samples（真值主库）
    exclude : 需要剔除的样本 entry（LOO 自评防泄漏），可为单个或集合
    mode    : 'pos'（仅带位）/ 'geom'（带型+宽度）/ 'semantic'（geom+修饰词，默认）
    返回 [{'group', 'score', 'best_entry', 'coverage_query', 'coverage_candidate'}]
    score 为双向覆盖 F1 ∈ [0,1]；coverage_query 是"查询带位被覆盖"的比例（主证据）。
    """
    q = bands_vector(bands, mode=mode)
    if not q:
        return []
    excluded = {exclude} if isinstance(exclude, str) else set(exclude or ())
    best = {}
    for s in samples:
        entry = s.get('entry')
        if entry in excluded:
            continue
        truth_groups = [g for g in (s.get('groups') or []) if g]
        if not truth_groups:
            continue
        v = sample_vector(s.get('features') or [])
        if not v:
            continue
        cq = coverage(q, v, tol, mode)     # 查询带位被候选覆盖
        if cq <= 0:
            continue
        cs = coverage(v, q, tol, mode)     # 候选带位被查询覆盖（反泛化）
        f1 = 2 * cq * cs / (cq + cs) if (cq + cs) else 0.0
        for g in truth_groups:
            if f1 > best.get(g, (0.0, None, 0.0, 0.0))[0]:
                best[g] = (f1, entry, cq, cs)
    ranked = [{'group': g, 'score': round(f1, 4), 'best_entry': entry,
               'coverage_query': round(cq, 4), 'coverage_candidate': round(cs, 4)}
              for g, (f1, entry, cq, cs) in best.items()]
    ranked.sort(key=lambda r: -r['score'])
    return ranked[:topn]
