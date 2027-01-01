---
name: ecospeclib
description: ECOSTRESS/ASTER 光谱库检索与吸收带分析。当用户要求查询/筛选 ECOSTRESS（ecospeclib-all）光谱库中任何矿物/岩石样本（橄榄石、辉石、长石、云母等）、提取 TIR/VSWIR 特征吸收带中心波长或深度、构建成分-光谱标定（Fo↔10.7µm）、或处理 .spectrum.txt/.ancillary.txt 数据时使用。
---

# ecospeclib

使用 ECOSPECLIB 指向已取得的光谱库，核对光谱与配套的元数据。

从项目根目录运行 python spectral_skill_integration.py --help 查看入口。对照 references/band-protocol.md 检查波长单位、测量窗口和连续统处理。明确区分原始谱和去连续统谱的结果。缺少数据时说明限制。保留样本标识和证据位置，候选解释需经复核才能写入知识库。
