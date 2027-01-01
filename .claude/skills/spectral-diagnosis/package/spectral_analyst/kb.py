# -*- coding: utf-8 -*-
"""band_kb 知识库加载与查询"""
import json
from pathlib import Path

KB_PATH = Path(__file__).resolve().parent.parent / 'band_kb.json'

# 传感器容差（nm）：1nm 级与 10nm 级两档，评分按距离线性衰减
TOL_FINE = 0.003
TOL_COARSE = 0.010

# near_entries 是“实测离散带位”检索；区间端点、负诊断、饱和/平坦段等仍保留在
# 语料层，但不作为吸收带中心参与候选评分。
INDEXABLE_TYPES = {'band', 'edge', 'peak', 'downturn', 'upturn', 'inflection'}

# archive 原生族 → 清单中文组（一对多双投用于复合族）
GROUP_EN2CN = {
    'Mica': ['白云母 muscovite'], 'Illite': ['伊利石 illite'],
    'Chlorite': ['绿泥石 chlorite'],
    'Montmorillonite': ['蒙脱石 montmorillonite'],
    'Smectite': ['蒙脱石 montmorillonite', '皂石 saponite'],
    'Kaolinite-Serpentine': ['高岭石 kaolinite', '蛇纹石 serpentine'],
    'Talc-Pyrophyllite': ['滑石 talc', '叶腊石 pyrophyllite'],
    'Calcite': ['方解石 calcite'], 'Aragonite': ['方解石 calcite'],
    'Dolomite': ['白云石 dolomite'], 'Rhodochrosite': ['菱锰矿 rhodochrosite'],
    'Alunite': ['明矾石 alunite'],
    'Hematite': ['赤铁矿 hematite'], 'Nanohematite': ['赤铁矿 hematite'],
    'Goethite': ['针铁矿 goethite'],
    'Olivine': ['橄榄石 olivine'], 'Pyroxene': ['辉石 pyroxene'],
    'Amphibole': ['角闪石 amphibole'], 'Garnet': ['石榴子石 garnet'],
    'Vermiculite': ['蛭石 vermiculite'], 'Malachite': ['孔雀石 malachite'],
}


class BandKB:
    def __init__(self, path=None):
        self.path = Path(path) if path else KB_PATH
        self.data = json.loads(self.path.read_text(encoding='utf-8'))
        self.mechanisms = self.data['mechanism_rules']
        self.entries = self.data['expert_entries']
        self.chemistry = self.data['entry_chemistry']
        self.calibrations = self.data['calibrations']
        self.quality = self.data['quality_rules']
        # 带位索引：波长 → entries
        self._index = {}
        for e in self.entries:
            if e.get('excluded') or e.get('polarity') == 'absent':
                continue          # 剔除样本与负诊断不进入正向带位检索
            if e.get('value_kind', 'discrete') != 'discrete':
                continue          # 区间端点保留在语料层，不冒充离散带中心
            if e.get('feature_type', 'band') not in INDEXABLE_TYPES:
                continue
            self._index.setdefault(round(e['wavelength'], 4), []).append(e)

    def mechanism_audit(self):
        """惰性加载 mechanism_audit_library.json（workbench 全库机理核验逐卡记录）。

        缺失时返回空列表——未建模候选提示等洞察随之降级为空，不影响主流程。
        """
        if getattr(self, '_mech_audit', None) is None:
            p = self.path.parent / 'mechanism_audit_library.json'
            self._mech_audit = (json.loads(p.read_text(encoding='utf-8'))
                                if p.exists() else [])
        return self._mech_audit

    def library_samples(self):
        """惰性加载 sample_parse_library.json（真值主库，与 band_kb 同 rev 同步）。

        缺失时返回空列表——相似度检索通道随之降级为空结果，不影响主流程。
        """
        if getattr(self, '_lib_samples', None) is None:
            p = self.path.parent / 'sample_parse_library.json'
            self._lib_samples = (json.loads(p.read_text(encoding='utf-8'))['samples']
                                 if p.exists() else [])
        return self._lib_samples

    def mechanism_for(self, wl):
        """带位落入的机理规则（可能多条）"""
        return [m for m in self.mechanisms if m['band_min'] <= wl <= m['band_max']]

    def near_entries(self, wl, tol=TOL_COARSE, limit=20):
        """带位邻近的专家条目，按距离排序"""
        hits = []
        for w, es in self._index.items():
            d = abs(wl - w)
            if d <= tol:
                for e in es:
                    hits.append((d, e))
        hits.sort(key=lambda x: x[0])
        return hits[:limit]

    def chemistry_for(self, entry):
        return self.chemistry.get(entry)

    def calibration_for(self, wl):
        """带位落入定版标定 valid 区间 → 返回模型（可能多个）"""
        out = []
        for c in self.calibrations:
            lo, hi = c['valid']
            if lo <= wl <= hi:
                out.append(c)
        return out

    def _load_full(self):
        """USGS 全库带形索引（惰性加载；缺失时 None）"""
        if getattr(self, '_full_loaded', False):
            return self._full_index
        self._full_loaded = True
        self._full_index = {}
        p = self.path.parent / 'usgs_full_bands.json'
        if not p.exists():
            return self._full_index
        data = json.loads(p.read_text(encoding='utf-8'))
        for r in data['bands']:
            self._full_index.setdefault(round(r['center'], 3), []).append(r)
        return self._full_index

    def shape_matches(self, wl, width=None, asym=None, tol=TOL_COARSE):
        """全库带形匹配 → [(score, 中文组)]（按 archive 族聚合后经 GROUP_EN2CN 映射）"""
        import math
        idx = self._load_full()
        if not idx:
            return []
        best = {}    # 英文族 → 最高分
        for c, rows in idx.items():
            d = abs(wl - c)
            if d > tol:
                continue
            cs = 1.0 - d / tol
            for r in rows:
                s = cs
                if width and r.get('width'):
                    s *= math.exp(-abs(width - r['width']) / (width + 0.01))
                if asym is not None and r.get('asymmetry') is not None:
                    s *= math.exp(-abs(asym - r['asymmetry']) / 0.6)
                g = r.get('group') or ''
                if s > best.get(g, 0.0):
                    best[g] = s
        out = {}
        for eng, s in best.items():
            for cn in GROUP_EN2CN.get(eng, []):
                out[cn] = max(out.get(cn, 0.0), s)
        return [(s, cn) for cn, s in sorted(out.items(), key=lambda x: -x[1])]

    def quality_hits(self, text):
        """文本命中质量规则（黑名单等）"""
        return [q for q in self.quality
                if q['id'].startswith('blacklist') and q['id'].split('_')[1] in text]

    def group_prior_for(self, wl):
        """带位落入组级诊断带区间的组名列表"""
        out = []
        for g, bands in self.data.get('group_bands', {}).items():
            for lo, hi in bands:
                if lo <= wl <= hi:
                    out.append(g)
                    break
        return out

    def candidate_scores(self, wl, tol=TOL_COARSE):
        """单带 → {条目: (总分, 距离, 条目对象)}"""
        scores = {}
        for d, e in self.near_entries(wl, tol=tol):
            s = max(0.0, 1.0 - d / tol)   # 距离衰减 [0,1]
            scores.setdefault(e['entry'], (0.0, 9.9, e))
            prev = scores[e['entry']]
            scores[e['entry']] = (prev[0] + s, min(prev[1], d), e)
        return scores
