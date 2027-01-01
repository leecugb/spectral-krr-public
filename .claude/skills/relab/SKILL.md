---
name: relab
description: RELAB 光谱库（Brown Univ./NASA PDS，23,606 谱）检索与吸收带分析。当用户要求查询/筛选 RELAB 中任何矿物/岩石/土壤样本、提取 VNIR/TIR 特征吸收带中心波长或深度、做跨库（USGS splib07 / ECOSTRESS）联合标定、或处理 .tab/.xml PDS4 数据时使用。
---

# relab

使用 RELAB 指向本地库，保留原始记录、测量条件与 PDS4 标签。

从项目根目录运行 python spectral_skill_integration.py --help 查看入口。对照 references/band-protocol.md 检查波长单位、测量窗口和连续统处理。明确区分原始谱和去连续统谱的结果。缺少数据时说明限制。保留样本标识和证据位置，候选解释需经复核才能写入知识库。
