# -*- coding: utf-8 -*-
"""Detect bands, interpret individual observations and aggregate candidates into a spectrum
report."""
import numpy as np

from .detect import detect_bands
from .explain import explain_band, rank_candidates
from .insights import mica_structure_insight, unmodeled_hints, water_hydroxyl_insight
from .kb import BandKB
from .similarity import rank_similar


def load_spectrum(path):
    """Read wavelength and reflectance columns from CSV, TSV or plain text, skipping comments
    and headers."""
    rows = []
    for line in open(path, encoding='utf-8', errors='replace'):
        line = line.strip()
        if not line or line.startswith('#') or line[0] not in '-+.0123456789':
            continue
        try:
            vals = [float(x) for x in line.replace(',', ' ').split()]
            if len(vals) >= 2:
                rows.append(vals[:2])
        except ValueError:
            continue
    if len(rows) < 2:
        raise ValueError(f'{path}: 未读到有效两列数据')
    data = np.array(rows)
    if data.ndim != 2 or data.shape[1] < 2:
        raise ValueError(f'{path}: 需要两列（波长 反射率）')
    wl, refl = data[:, 0], data[:, 1]
    if np.nanmedian(wl) > 100:          # Convert wavelengths from nm to µm when needed.
        wl = wl / 1000
    if np.nanmedian(refl) > 10:         # Convert percent reflectance to a fraction.
        refl = refl / 100
    order = np.argsort(wl)
    return wl[order], refl[order]


def analyze_spectrum(wl, refl, kb=None, depth_min=0.02, noise_std=None,
                     wl_min=0.30, wl_max=2.50, exclude_entry=None):
    """Return a structured report. Pass the query entry as exclude_entry for leave-one-out
    retrieval."""
    kb = kb or BandKB()
    bands = detect_bands(wl, refl, depth_min=depth_min, noise_std=noise_std,
                         wl_min=wl_min, wl_max=wl_max)
    band_reports = [explain_band(b['center'], kb=kb) for b in bands]
    # Attach measured parameters to each interpretation.
    for b, r in zip(bands, band_reports):
        r.update({'depth': b['depth'], 'width': b['width'], 'reliable': b['reliable']})
    ranked = rank_candidates(bands, kb=kb)
    similar = rank_similar(bands, kb.library_samples(), exclude=exclude_entry)
    centers = [b['center'] for b in bands]
    insights = {
        'water_hydroxyl': water_hydroxyl_insight(list(wl), list(refl)),
        'mica_structure': mica_structure_insight(centers),
        'unmodeled_hints': unmodeled_hints(centers, kb.mechanism_audit()),
    }
    return {'bands': band_reports, 'candidates': ranked[:15],
            'similarity': similar, 'insights': insights,
            'n_bands': len(bands), 'kb_version': kb.data['meta'].get('version')}


def format_report(rep, path=None):
    """Format the report as Markdown."""
    L = []
    L.append(f"# 光谱分析报告{'（' + str(path) + '）' if path else ''}\n")
    L.append(f"检测到 **{rep['n_bands']}** 个吸收带（0.3–2.5 µm，CR 深度阈限）。\n")
    for b in rep['bands']:
        L.append(f"\n## 带位 {b['wavelength']} µm（深度 {b['depth']}, reliable={b['reliable']}）")
        fam = b['confidence']['families']
        L.append(f"- 机理：{'；'.join(m['mechanism'] for m in b['mechanism']) or '未命中规则'}")
        if fam:
            L.append(f"- 矿物族先验：{'、'.join(fam)}")
        L.append(f"- 置信度：{b['confidence']['score']}/100（{'；'.join(b['confidence']['parts'])}）")
        for c in b['calibrations']:
            L.append(f"- ⚖️ 定版标定：**{c['model']}**（{(c.get('stats') or '')}；{c['validity']}）")
        if b['candidates']:
            L.append("- 候选条目（带位距离 → 得分）：")
            for c in b['candidates'][:6]:
                L.append(f"  - `{c['entry']}`（{c['group']}）Δ{c['distance_nm']}nm 得分{c['score']}：{c['quote']}")
        for w_ in b['warnings']:
            L.append(f"- ⚠️ {w_}")
    L.append("\n## 候选矿物排序（多带共现聚合）\n")
    for c in rep['candidates']:
        chem = f" 化学={'、'.join(f'{k}{v:g}' for k, v in list(c['chemistry'].items())[:6])}…" if c['chemistry'] else ''
        L.append(f"- **{c['entry']}**（{c['group']}）得分 {c['score']}，带位命中 {c['hits']}{chem}")
        L.append(f"  > {c['quote']}")
    if rep.get('similarity'):
        L.append("\n## 样本级相似检索（真值库特征组合比对）\n")
        for s in rep['similarity'][:3]:
            L.append(f"- **{s['group']}** 相似度 {s['score']}（查询带位覆盖 {s['coverage_query']}），"
                     f"最佳匹配 `{s['best_entry']}`")
        L.append("  > 与上方多带共现互为独立证据；冲突时回到六步判读与定版口径。")
    ins = rep.get('insights') or {}
    if ins:
        wh = ins.get('water_hydroxyl') or {}
        L.append("\n## 机理洞察（mechanism_audit 规则复算）\n")
        L.append(f"- 水/羟基：**{wh.get('conclusion')}**"
                 f"（1.4 µm 深度 {wh.get('depth_1_4')}，1.9 µm 深度 {wh.get('depth_1_9')}；candidate）")
        ms = ins.get('mica_structure') or {}
        if ms.get('band_positions_2.0_2.5'):
            L.append(f"- 云母结构溯因：**{ms.get('inferred_structure')}**"
                     f"（2.0–2.5 µm 带位 {ms['band_positions_2.0_2.5']}；candidate）")
        for h in (ins.get('unmodeled_hints') or [])[:3]:
            L.append(f"- 未建模候选提示：`{h['entry']}` {h['center']} µm（depth={h['depth']}）"
                     f"——{h['note']}")
    L.append("\n> 注：结果为知识库支持的候选排序，非唯一鉴定；适用边界见各标定模型 validity 与质量规则。")
    return '\n'.join(L)
