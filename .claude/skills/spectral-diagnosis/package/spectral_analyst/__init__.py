"""spectral_analyst — 知识增强的光谱分析工具（P2 引擎）

基于 Clark 1999 机理知识库（band_kb.mechanism_rules）+ USGS 专家讨论清单
（band_kb.expert_entries/entry_chemistry）+ 项目定版标定（calibrations）+
质量规则（quality_rules），对 0.3-2.5 µm 谱段做：
  - 全谱多带检测（滑窗 CR + 顶点 + 深度阈值）
  - 单带解释（机理归属 + 候选矿物 + 专家证据 + 标定模型 + 置信度）
  - 候选矿物聚合排序（多带共现）
  - 样本级相似度检索（真值库特征组合比对，LOO 防自匹配；v0.3.0 起）
  - 机理洞察（水/羟基判别、云母结构溯因、未建模候选提示；v0.5.0 起）
定位：决策支持，输出候选与证据，不做唯一鉴定。
"""
__version__ = '0.5.0'

from .kb import BandKB
from .detect import detect_bands
from .explain import explain_band, rank_candidates
from .analyze import analyze_spectrum
from .semantic_features import characterize_feature
from .similarity import rank_similar
from .insights import (mica_structure_insight, unmodeled_hints,
                       water_hydroxyl_insight)

__all__ = ['BandKB', 'detect_bands', 'explain_band', 'rank_candidates',
           'analyze_spectrum', 'characterize_feature', 'rank_similar',
           'water_hydroxyl_insight', 'mica_structure_insight', 'unmodeled_hints',
           '__version__']
