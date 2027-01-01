---
name: usgs-splib
description: USGS splib07 光谱库检索与吸收带分析。当用户要求查询/筛选 USGS 光谱库中任何矿物样本（白云母、绿泥石、蒙脱石、高岭石等）、按矿物族（group）批量检索、提取特征吸收带中心波长或深度、构建成分-光谱代理（wv2200、Fe/Mg 标定）、读取化学成分（主量/痕量/检出限）或处理 splib07a 数据时使用。
---

# usgs-splib

使用 USGS_SPLIB 指向本地光谱库，保留仪器、测量方式和波长轴标识。

从项目根目录运行 python spectral_skill_integration.py --help 查看入口。对照 references/band-protocol.md 检查波长单位、测量窗口和连续统处理。明确区分原始谱和去连续统谱的结果。缺少数据时说明限制。保留样本标识和证据位置，候选解释需经复核才能写入知识库。
