# -*- coding: utf-8 -*-
"""机理洞察（mechanism_audit_library.json 知识接入）。

把 workbench 全库机理核验（2026-12-15 v3）中**已验证的推理规则**用于新谱：
1. 水/羟基判别（1.4 µm OH 泛频 vs 1.9 µm 水合频深度矩阵）
2. 云母结构溯因（AlOH 2.2 µm vs MgOH 2.32/2.38 µm 组合带）
3. 未建模候选提示（库内强吸收但专家未建带，仅作提示，**不自动建带**）

阈值与 workbench `mechanism_audit.py` 保持一致：
  depth < 0.003 → below_noise；< 0.02 → weak_present；≥ 0.02 → present。
所有结论都是**候选**，置信度标注 candidate，不替代专家裁定。
"""
from __future__ import annotations

# 与 mechanism_audit.py 相同的深度分级
NOISE = 0.003
WEAK = 0.02


def _cr_min_depth(x, y, lo, hi):
    """[lo,hi] 内以端点连线为连续统的 CR 极小深度；极小落在端点则视为无效（返回 None）。

    与审计器 curve_cr_min(exclude_endpoint=True) 同口径：端点极小往往是
    连续统倾斜伪影，不能当作吸收带深度。
    """
    idx = [i for i in range(len(x)) if lo <= x[i] <= hi]
    if len(idx) < 3:
        return None
    i0, i1 = idx[0], idx[-1]
    if x[i1] == x[i0]:
        return None
    best = None
    for i in idx:
        c = y[i0] + (y[i1] - y[i0]) * (x[i] - x[i0]) / (x[i1] - x[i0])
        if abs(c) < 1e-12:
            continue
        depth = 1 - y[i] / c
        if best is None or depth > best:
            best = depth
    if best is None:
        return None
    if best <= 0:
        return best          # 负深度=该窗无吸收（CR>1），如实返回
    # 端点极小检查：若最深点在窗口端点，按审计口径排除
    imin = min(idx, key=lambda i: y[i] / (y[i0] + (y[i1] - y[i0]) * (x[i] - x[i0]) / (x[i1] - x[i0]) or 1e-12))
    if imin in (i0, i1):
        return None
    return best


def water_hydroxyl_insight(x, y):
    """水/羟基判别：1.4 与 1.9 µm 的 CR 深度矩阵。

    返回 {'depth_1_4', 'depth_1_9', 'conclusion', 'rule', 'confidence'}。
    conclusion ∈ water_present / hydroxyl_only / weak_or_absent / mixed / no_coverage。
    """
    d14 = _cr_min_depth(x, y, 1.35, 1.45)
    d19 = _cr_min_depth(x, y, 1.85, 1.95)
    if d14 is None and d19 is None:
        conclusion = 'no_coverage'
    elif (d19 or 0) >= WEAK:
        conclusion = 'water_present'              # 1.9 有吸收 → 分子水
    elif (d19 or 0) < NOISE and (d14 or 0) >= WEAK:
        conclusion = 'hydroxyl_only'              # 仅 1.4 → 纯 OH，少水
    elif (d14 or 0) >= WEAK or (d19 or 0) >= NOISE:
        conclusion = 'mixed'                      # 1.4 强、1.9 弱但非零 → 羟基为主、含少量水
    else:
        conclusion = 'weak_or_absent'
    return {'depth_1_4': None if d14 is None else round(d14, 4),
            'depth_1_9': None if d19 is None else round(d19, 4),
            'conclusion': conclusion,
            'rule': 'water_vs_hydroxyl_1.4_1.9（mechanism_audit 同口径）',
            'confidence': 'candidate'}


def mica_structure_insight(centers):
    """云母结构溯因：2.0–2.5 µm 组合带位 → 八面体类型候选。

    与审计器一致：有 (2.28,2.42) 且无 (2.18,2.24) → trioctahedral_MgOH；
    有 (2.18,2.24) → dioctahedral_AlOH；否则 mixed_or_indeterminate。
    """
    positions = sorted(c for c in centers if 2.0 < c < 2.5)
    if not positions:
        return {'inferred_structure': 'no_band_in_2.0_2.5', 'band_positions_2.0_2.5': [],
                'confidence': 'candidate'}
    has_mg = any(2.28 < c < 2.42 for c in positions)
    has_al = any(2.18 < c < 2.24 for c in positions)
    struct = ('trioctahedral_MgOH' if has_mg and not has_al
              else 'dioctahedral_AlOH' if has_al else 'mixed_or_indeterminate')
    return {'inferred_structure': struct, 'band_positions_2.0_2.5': positions,
            'rule': 'AlOH 2.2 vs MgOH 2.32/2.38（mechanism_audit 同口径）',
            'confidence': 'candidate(溯因推断)'}


def unmodeled_hints(centers, audit_records, tol=0.02, depth_min=0.05, topn=5):
    """未建模候选提示：库内强吸收但专家未建带。

    audit_records : mechanism_audit_library.json 的逐卡记录（list）
    返回 [{'entry', 'center', 'depth', 'endpoints', 'mechanism_candidates', 'note'}]，
    按 depth 降序。**只作提示，不构成自动建带建议**（报告原话）。
    """
    hints = []
    for rec in audit_records or []:
        entry = rec.get('entry')
        for c in rec.get('unmodeled_candidates') or []:
            center = c.get('center')
            depth = c.get('depth') or 0.0
            if center is None or depth < depth_min:
                continue
            d = min((abs(center - q) for q in centers), default=1e9)
            if d <= tol:
                hints.append({'entry': entry, 'center': center,
                              'depth': round(depth, 4),
                              'position_delta': round(d, 4),
                              'endpoints': c.get('endpoints'),
                              'mechanism_candidates': c.get('mechanism_candidates') or [],
                              'note': '库内未建模强吸收，仅供专家裁定参考，不自动建带'})
    hints.sort(key=lambda h: -h['depth'])
    return hints[:topn]
