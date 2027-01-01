---
name: spectral-diagnosis
description: 光谱智能诊断分析。当用户提供 VNIR-SWIR（0.3–2.5 µm）光谱（文件或数据）要求诊断矿物/解释吸收带/判断混合矿物组成/识别带位归属，或要求对光谱做诊断报告、批量初筛、带位解释时使用。
---

# spectral-diagnosis

使用随附的只读知识快照。项目根目录的 sample_parse_cards_20261022/ 提供可查阅的解析卡。

从项目根目录运行 python spectral_skill_integration.py --help 查看入口。对照 references/band-protocol.md 检查波长单位、测量窗口和连续统处理。明确区分原始谱和去连续统谱的结果。缺少数据时说明限制。保留样本标识和证据位置，候选解释需经复核才能写入知识库。
