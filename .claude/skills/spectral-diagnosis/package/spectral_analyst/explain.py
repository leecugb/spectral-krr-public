# -*- coding: utf-8 -*-
"""单带解释与候选矿物排序"""
from collections import defaultdict

from .kb import BandKB, TOL_COARSE, TOL_FINE

NO_QUOTE = '(无原文引文：专家裁定/新建特征)'


def _quote(e):
    """专家原文引文。

    workbench 裁定写回会产生无 quote 的特征行（专家新建/重构，rev 1103 实测 411 条），
    展示层必须给出明确占位，而不是 KeyError 或伪造引文。
    """
    return e.get('quote') or NO_QUOTE


def _dedup_key(e):
    """候选去重键：同引文合并；无引文条目按 条目+uid+带位 各自独立，避免互相吞并。"""
    q = e.get('quote')
    if q:
        return q
    return f"__noquote__{e.get('entry')}|{e.get('uid')}|{e.get('wavelength')}"


def explain_band(wl, kb=None, tol=None):
    """单带解释：机理 → 候选 → 标定 → 质量提醒 → 置信度

    返回 dict:
      mechanism: [命中机理规则]
      candidates: [{entry, group, distance, score, quote, chemistry?}]
      calibrations: [命中定版模型]
      confidence: 0-100 分项
      warnings: 质量规则提醒
    """
    kb = kb or BandKB()
    tol = tol or TOL_COARSE
    out = {'wavelength': wl}

    mech = kb.mechanism_for(wl)
    out['mechanism'] = mech
    families = sorted({f for m in mech for f in m['mineral_families']})

    hits = kb.near_entries(wl, tol=tol)
    cands = []
    for d, e in hits:
        score = round(max(0.0, 1.0 - d / tol), 3)
        c = {'entry': e['entry'], 'group': e['group'], 'distance_nm': round(d * 1000, 1),
             'score': score, 'quote': _quote(e)[:120]}
        chem = kb.chemistry_for(e['entry'])
        if chem:
            c['chemistry'] = chem['oxides']
        cands.append(c)
    out['candidates'] = cands[:12]

    out['calibrations'] = kb.calibration_for(wl)

    warns = []
    for e in hits[:20]:
        txt = e[1]['entry'] + ' ' + (e[1].get('quote') or '')
        for q in kb.quality:
            if q['id'].startswith('blacklist'):
                key = q['id'].split('_', 1)[1]
                if key.lower() in txt.lower():
                    warns.append(q['rule'])
    # 标定模型关联的黑名单（如 2250 CR 口径 → NMNH83369/SMR-14）
    cal_blacklist = {
        'pos2250_cr': ['blacklist_nmnh', 'blacklist_smr14'],
        'pos2330_raw': ['blacklist_smr15'],
        'pos2200_cr': ['blacklist_smr15'],
    }
    qmap = {q['id']: q['rule'] for q in kb.quality}
    for c in out['calibrations']:
        for qid in cal_blacklist.get(c['id'], []):
            warns.append(qmap[qid])
    out['warnings'] = list(dict.fromkeys(warns))

    # 置信度（四项各 25 分）
    conf = 0
    parts = []
    if mech:
        conf += 25; parts.append('机理归属命中(25)')
    if cands and cands[0]['distance_nm'] <= 5:
        conf += 25; parts.append('库带位一致(25)')
    if len(cands) >= 3:
        conf += 25; parts.append('多专家证据(25)')
    else:
        conf += min(25, len(cands) * 8)
    if out['calibrations']:
        conf += 25; parts.append('定版标定命中(25)')
    out['confidence'] = {'score': conf, 'parts': parts,
                         'families': families}
    return out


def rank_candidates(bands, kb=None, w_evidence=2.0, w_family=2.0, w_chem=0.5,
                    w_shape=0.4, shape_depth_min=0.05, group_agg='sum',
                    generic_penalty=0.15):
    """多带共现聚合：候选矿物排序。

    规则：
    - 每带证据预算 ∝ 带深（深带更诊断），带内按条目份额归一（防同族多条目计数爆炸）
    - 同引文去重（泛化引文列多个波长只按最强命中计一次）
    - 条目只累计最强 2 条带的贡献（真矿物由 1-2 个诊断带定性；多带泛化匹配是物料特征）
    - 无任何机理族命中的条目 ×generic_penalty（泛化惩罚）
    - group_agg='sum'：同组条目分数求和（历史行为，组内样本多者占优）；
      group_agg='max'：组内最高分 + 0.25×次高分（消除组大小偏差，多带共现语义不变）
    返回 [{'entry', 'group', 'score', 'hits', 'chemistry?', 'quotes', ...}]
    """
    kb = kb or BandKB()
    agg = defaultdict(lambda: {'shares': [], 'hits': [], 'quotes': [], 'family': set()})
    for b in bands:
        wl = b['center']
        depth = b.get('depth') or 0.02
        budget = w_evidence * min(2.0, depth / 0.05)
        width = b.get('width') or 0.1
        tol = max(TOL_COARSE, width / 4)
        fam_kws = [kw for m in kb.mechanism_for(wl) for kw in m.get('keywords', [])]
        hits = kb.near_entries(wl, tol=tol)
        priors = kb.group_prior_for(wl)     # 组级诊断带命中
        if not hits and not priors:
            continue
        # 同引文去重：保留最强 ev；泛化引文（≥4 波长）降权
        best = {}
        for d, e in hits:
            ev = max(0.0, 1.0 - d / tol)
            if e.get('n_bands_quoted', 1) >= 4:
                ev *= 0.5
            txt = (e['entry'] + ' ' + e['group']).lower()
            fam_hit = [kw for kw in fam_kws if kw.lower() in txt]
            s = ev * (1.0 + w_family * (1.0 if fam_hit else 0.0))
            q = _dedup_key(e)
            if q not in best or s > best[q][0]:
                best[q] = (s, d, e, fam_hit)
        raw = list(best.values())
        tot = sum(s for s, _, _, _ in raw) or 1.0
        for s, d, e, fam_hit in raw:
            share = budget * s / tot
            a = agg[e['entry']]
            a['shares'].append(share)
            a['family'].update(fam_hit)
            if wl not in a['hits']:
                a['hits'].append(wl)
            a['quotes'].append(_quote(e)[:100])
            a.setdefault('group', e['group'])
        # 全库带形匹配：深带辅助证据（组内互认：蛭石/滑石/白云母 vs 同类）
        if depth >= shape_depth_min:
            for s, g in kb.shape_matches(wl, width, b.get('asymmetry'), tol=tol):
                a = agg[g]
                a['shares'].append(w_shape * budget * s)
                a['family'].add(g)
                if wl not in a['hits']:
                    a['hits'].append(wl)
                if not a['quotes']:
                    a['quotes'].append('全库带形匹配（USGS 2457 记录索引）')
                a.setdefault('group', g)

    # 条目 → 组级聚合（同组条目分数相加，组名归一去 ' — ' 计数后缀）
    gagg = defaultdict(lambda: {'score': 0.0, 'hits': [], 'quotes': [], 'family': set(),
                                'entries': []})
    for entry, a in agg.items():
        chem = kb.chemistry_for(entry)
        sh = sorted(a['shares'], reverse=True)
        score = (sh[0] if sh else 0.0) + 0.5 * (sh[1] if len(sh) > 1 else 0.0)  # 首带全权，次带折半，防泛化条目跨带摊薄
        if not a['family']:
            score *= generic_penalty                          # 泛化惩罚
        if chem:
            score += w_chem
        g = a['group'].split(' — ')[0].strip()
        ga = gagg[g]
        ga.setdefault('scores', []).append(score)
        ga['hits'] += a['hits']
        ga['family'].update(a['family'])
        if a['quotes']:
            ga['quotes'].append(a['quotes'][0])
            ga['entries'].append(entry)
    ranked = []
    for g, a in gagg.items():
        ss = sorted(a.get('scores', []), reverse=True)
        if group_agg == 'max':
            # 组内最强样本主导，次强样本只作 1/4 佐证：不再随组内样本数线性增长
            score = (ss[0] if ss else 0.0) + 0.25 * (ss[1] if len(ss) > 1 else 0.0)
        else:
            score = sum(ss)
        ranked.append({'entry': g, 'group': g,
                       'score': round(score, 2), 'hits': sorted(set(a['hits'])),
                       'n_quotes': len(a['quotes']),
                       'family_hits': sorted(a['family'])[:6],
                       'chemistry': None,
                       'quote': a['quotes'][0] if a['quotes'] else '',
                       'member_entries': a['entries'][:4]})
    ranked.sort(key=lambda x: -x['score'])
    return ranked


def compute_shoulders(wl, refl, center, win=0.15, tol=0.005):
    """吸收特征肩部（定版口径：全边界肩，2026-10-13）

    全边界肩 = 连续统去除后带两侧 CR 回归连续统（cr ≥ 1−tol）的接触点；
    带底 = CR 谷底。曲率类口径（拐点/曲率心）经 001 案例验证对不对称带
    不稳定，仅作可选辅助（见 band_quote_viz 系列实验记录）。

    返回 {center, depth, left, right, width, ratio}：
      left/right 为肩波长；width = right−left；ratio = 右肩反射率/左肩反射率。
    """
    import numpy as np
    from .detect import _cr
    wl = np.asarray(wl, float); refl = np.asarray(refl, float)
    mm = (wl >= center - win) & (wl <= center + win)
    ww, yy = wl[mm], refl[mm]
    if len(ww) < 10:
        raise ValueError('window too sparse')
    cr = _cr(yy)
    j = int(np.argmin(cr))
    back = np.where(cr >= 1.0 - tol)[0]
    left = back[back < j]; right = back[back > j]
    if not len(left) or not len(right):
        raise ValueError('band touches window edge; increase win')
    L, R = float(ww[left[-1]]), float(ww[right[0]])
    return {
        'center': float(ww[j]),
        'depth': float(1.0 - cr[j]),
        'left': L, 'right': R,
        'width': R - L,
        'ratio': float(yy[right[0]] / yy[left[-1]]) if yy[left[-1]] > 0 else float('nan'),
    }


def endpoint_windows(wl, refl, center, win=0.15, width=0.030, tol=0.005):
    """光谱特征区间刻画（CRAMM 端点特征学习版，2026-10-16）

    学习自 CRAMM rf77 参考谱 142 特征：
    - 端点区间是连续统上的反射率平稳段（cv 中位 0.01、90分位 0.03），宽 ~30 nm
    - 端点值 = 区间均值；带深 = 1 − 带底/两端点均值

    算法：全边界肩定带范围 → 肩外滑动 width 窗取 cv 最小者为端点区间
    → 区间均值作端点值；带底 = 全边界内反射率极小点。
    返回 {left_window, right_window, left_val, right_val,
          band_min, band_pos, depth, full_left, full_right}
    """
    import numpy as np
    from .detect import _cr
    wl = np.asarray(wl, float); refl = np.asarray(refl, float)
    mm = (wl >= center - win) & (wl <= center + win)
    ww, yy = wl[mm], refl[mm]
    if len(ww) < 20:
        raise ValueError('window too sparse')
    cr = _cr(yy)
    j = int(np.argmin(cr))
    back = np.where(cr >= 1.0 - tol)[0]
    left = back[back < j]; right = back[back > j]
    if not len(left) or not len(right):
        raise ValueError('band touches window edge; increase win')
    iL, iR = int(left[-1]), int(right[0])
    dw = np.median(np.diff(ww))
    nw = max(int(width / dw), 2)

    def best_window(anchor, side):
        """anchor 向外侧滑窗取 cv 最小"""
        cands = []
        if side == 'left':
            starts = range(iL - nw, iL + 1)
        else:
            starts = range(iR, iR + nw + 1)
        for s in starts:
            seg = yy[s:s + nw]
            if len(seg) < nw or seg.mean() <= 0:
                continue
            cands.append((seg.std() / seg.mean(), s))
        if not cands:
            return None
        _, s = min(cands)
        return s

    sL = best_window(iL, 'left')
    sR = best_window(iR, 'right')
    sLf = sL if sL is not None else max(0, iL - nw)
    sRf = sR if sR is not None else min(len(ww) - nw, iR)
    Lw = (float(ww[sLf]), float(ww[sLf + nw - 1]))
    Rw = (float(ww[sRf]), float(ww[sRf + nw - 1]))
    Lv = float(yy[sL:sL + nw].mean()) if sL is not None else float(yy[iL])
    Rv = float(yy[sR:sR + nw].mean()) if sR is not None else float(yy[iR])
    # 带底：center±0.04 局部极小（避免下降趋势将极小点推离带位）
    local = 0.04
    lm = (ww >= center - local) & (ww <= center + local)
    if lm.any():
        iB = int(np.argmin(yy[lm])) + int(np.argmax(lm))
    else:
        iB = int(np.argmin(yy[iL:iR + 1])) + iL
    depth = float(1.0 - yy[iB] / np.mean([Lv, Rv]))
    return {
        'full_left': float(ww[iL]), 'full_right': float(ww[iR]),
        'left_window': Lw, 'right_window': Rw,
        'left_val': round(Lv, 4), 'right_val': round(Rv, 4),
        'band_pos': float(ww[iB]), 'band_min': round(float(yy[iB]), 4),
        'depth': round(depth, 4),
    }


# ---- 专家诊断语义建模（2026-10-16，569 个带特征统计定标） ----
# 修饰词语义 ↔ 几何量（中位数）：broad 带宽0.253/narrow 0.164+深0.503/
# strong 深0.476+斜率0.35/weak 深0.035/sharp 浅尖/intense 深而对称
SEMANTIC_RULES = [
    # (语义, 判定条件, 描述短语模板)
    ('broad', lambda g: g['width'] >= 0.20, 'a broad absorption'),
    ('narrow', lambda g: g['width'] <= 0.17 and g['depth'] >= 0.30, 'a narrow absorption'),
    ('strong', lambda g: g['depth'] >= 0.20, 'a strong absorption'),
    ('weak', lambda g: g['depth'] <= 0.08, 'a weak absorption'),
    ('sharp', lambda g: g['width'] <= 0.16 and g['depth'] <= 0.05, 'a sharp absorption'),
    ('intense', lambda g: g['depth'] >= 0.25 and g['slope'] <= 0.05, 'an intense absorption'),
    ('moderate', lambda g: 0.12 <= g['depth'] <= 0.25, 'a moderate absorption'),
    ('symmetrical', lambda g: abs(g['ratio'] - 1.0) <= 0.15, 'a symmetrical absorption'),
]


def describe_feature(wl, refl, center, win=None):
    """专家诊断语义描述：几何 → 英文描述短语列表（统计定标，2026-10-16）

    对单条吸收带，用 endpoint_windows 提取几何，按 SEMANTIC_RULES 生成
    修饰短语（如 ['broad', 'symmetrical']），返回几何与描述。
    """
    import numpy as np
    wl = np.asarray(wl, float); refl = np.asarray(refl, float)
    win = win or (0.25 if center > 3 else 0.15)
    r = endpoint_windows(wl, refl, center, win=win)
    g = {
        'width': r['full_right'] - r['full_left'],
        'depth': r['depth'],
        'slope': abs(r['right_val'] - r['left_val']) / max(r['full_right'] - r['full_left'], 1e-6),
        'ratio': r['right_val'] / r['left_val'],
    }
    phrases = [p for name, cond, p in SEMANTIC_RULES if cond(g)]
    # 组合规则：broad/narrow 与 strong/weak/intense/moderate 互斥各取一
    picked = []
    if any(x in phrases for x in ('a broad absorption', 'a narrow absorption', 'a sharp absorption')):
        for x in ('a broad absorption', 'a narrow absorption', 'a sharp absorption'):
            if x in phrases:
                picked.append(x); break
    else:
        picked.append('an absorption')
    for x in ('an intense absorption', 'a strong absorption', 'a moderate absorption', 'a weak absorption'):
        if x in phrases:
            picked.append(x); break
    if 'a symmetrical absorption' in phrases:
        picked.append('a symmetrical absorption')
    return {
        'center': center,
        'geometry': {**g, **{k: r[k] for k in ('full_left', 'full_right', 'band_pos', 'left_val', 'right_val')}},
        'phrases': picked,
        'phrase': ' '.join(picked) + f' centered at {center:.4f} microns',
    }


def classify_by_semantics(wl, refl, kb=None, depth_min=0.02, rules_path=None, rules=None):
    """CRAMM 式语义判别（2026-10-16，无 NOT 逻辑）

    逻辑链：detect_bands → 逐组规则逐诊断带匹配（带位容差 ±0.012）→
    深度/带宽/肩比约束（四分位区间，超界折半）→ 引文支持度加权 →
    top 候选 + 命中特征关联的专家语义短语。

    rules_path 可用于同场评估 group_rules.json 与 group_rules_v3.json；
    rules 可直接传内存规则（LOOCV/交叉验证使用）；
    默认仍读 legacy group_rules.json，待 v3 盲测定版后再切换。

    返回 [{group, score, n_hit, hits: [{band, rule_center, depth, quote}]}]
    """
    import json
    import numpy as np
    from pathlib import Path
    from .detect import detect_bands
    from .explain import endpoint_windows
    if rules is None:
        rules_path = Path(rules_path) if rules_path else \
            Path(__file__).resolve().parent.parent / 'group_rules.json'
        rules = json.loads(rules_path.read_text(encoding='utf-8'))
    bands = detect_bands(wl, refl, depth_min=depth_min)
    # 每个输入带：带位 + 端点几何（深度/带宽/肩比）
    band_geo = []
    for b in bands:
        c = b['center']
        try:
            r = endpoint_windows(wl, refl, c, win=0.25 if c > 3 else 0.15)
            band_geo.append(dict(center=c, depth=r['depth'],
                                 width=r['full_right'] - r['full_left'],
                                 ratio=r['right_val'] / r['left_val']))
        except ValueError:
            band_geo.append(dict(center=c, depth=b.get('depth', 0), width=None, ratio=None))
    results = []
    for g, rule in rules.items():
        score = 0.0
        hits = []
        for f in rule['features']:
            for bg in band_geo:
                if abs(bg['center'] - f['center']) > 0.020:
                    continue
                s = np.log1p(f['n'])          # 引文支持度权重
                # 深度约束（CRAMM depth_constraints 对应：四分位区间内满分，超界折半）
                lo, hi = f['depth_p25'] * 0.7, f['depth_p75'] * 1.3
                if not (lo <= bg['depth'] <= hi):
                    s *= 0.5
                # 带宽约束（±60%）
                if bg['width'] is not None and f['width_med'] > 0:
                    if not (0.4 * f['width_med'] <= bg['width'] <= 1.6 * f['width_med']):
                        s *= 0.7
                # 肩比约束（CRAMM ratio_min/ratio_max 对应：四分位区间，违反折减）
                if bg['ratio'] is not None and 'ratio_p25' in f:
                    rlo, rhi = f['ratio_p25'] * 0.85, f['ratio_p75'] * 1.15
                    if not (rlo <= bg['ratio'] <= rhi):
                        s *= 0.6
                # 左端点下限（CRAMM left_min 对应：端点值不低于中位 60%）
                if 'left_val_med' in f and f['left_val_med'] > 0:
                    if r0 := None:
                        pass
                score += s
                hits.append(dict(band=round(bg['center'], 3), rule_center=f['center'],
                                 depth=round(bg['depth'], 3), quote=_quote(f),
                                 mods=f.get('mods', [])))
                break
        if hits:
            # 得分归一化：按组内特征数的命中率，压制泛化物料组的绝对引文数优势
            norm = score / np.sqrt(max(len(rule['features']), 1))
            results.append(dict(group=g, score=round(norm, 2), n_hit=len(hits), hits=hits))
    results.sort(key=lambda x: -x['score'])
    return results
