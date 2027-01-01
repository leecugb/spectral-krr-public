# splib07 官方技术文档（DS1035）知识蒸馏

来源：Kokaly, R.F., Clark, R.N., Swayze, G.A., et al., 2017, *USGS Spectral Library
Version 7*: U.S. Geological Survey Data Series 1035, 68 p.，https://doi.org/10.3133/ds1035。
USGS Data Series 1035（长期存档 DOI 10.5066/F7RR1WDJ）。
本文件是 SKILL.md 多条质量规则的**官方依据**；字段语义以此为准。2026-08-18 蒸馏。

## 1. 谱名串标识符（Table 1，官方）

谱名尾部串码 5–7 字符：`SSSSp` / `SSSSSp` / `SSSSppp` / `SSSSSSp`，
前半是仪器码，后半是纯度码（一个波长段一个字符）。

| 仪器码 | 波长范围 | 带通 | 仪器 |
|---|---|---|---|
| BECK | 0.2–3.0 µm | 标准设置 | Beckman 5270（定制改装） |
| ASDFR | 0.35–2.5 µm | 三探测器平均 5/12/11 nm | ASD Field Pro / FS3 / FS4 |
| ASDHR | 0.35–2.5 µm | 平均 5/9/9 nm | ASD FS3 高分辨 |
| ASDNG | 0.35–2.5 µm | 平均 5/6/6 nm | ASD FS4 hi-res Next Generation |
| AVIRIS | 0.37–2.5 µm | ~10 nm 全程 | AVIRIS-classic（1996 特性） |
| NIC4 | 1.12–216 µm | 4 cm⁻¹ 全程 | Nicolet 740 / Magna-IR 760 / 6700 FTIR |

**Nicolet 纯度码特殊**：1 字符 = 1.12–6 µm；2 字符 = 1.12–6 / 6–25 µm；
3 字符 = 1.12–6 / 6–25 / 25–150 µm；**>150 µm 未评估**（故 NIC4ccc 三码常见）。
其余仪器全谱段单一纯度码。

测量类型关键词（串码之后）：**AREF**（绝对反射率，尽量都已转换）/ **RREF**
（相对反射率——**Nicolet 全部如此**，不锈钢镜参考，有光损致反射率偏低、
吸收偏弱，跨仪器对比须用 scaled 版，官方例：Alunite GDS84 在 1.935 µm 处匹配
Beckman）/ **RTGC**（AVIRIS 辐射传输地面定标）/ **TRAN**（透射）。

## 2. 光谱纯度码 a/b/c/d/u（官方定义）

- **a**：有其他方法（XRD/镜下）支持无污染物，谱上也无污染特征。吸附水、
  CO₂ 流体包裹体属自然存在，仍评 a。
- **b**：谱看似纯，但分析显示有其他物质，可能抬/压反射率水平而**不产生
  可测的新吸收特征**（如石英稀释）；特征位置和形态有代表性。AVIRIS 植被
  因大气校正对不完备统评 b。
- **c**：有深度百分之几的弱污染特征。官方实例：PYX02 紫苏辉石含角闪石
  （窄带 1.4/2.3 µm 叠在宽辉石带上）；HS151 微斜长石 2–2.5 µm 弱特征
  （蚀变白云母，**长石的 1.4/2.2 µm 带不可用作鉴定**——长石无 OH，
  从分子式即可判归属）。
- **d**：显著污染，仅因是当前最好样本而保留，全库 <20 条，用前必读描述。
- **u**：分析/认识不足无法评级。

**3 µm 吸收例外**：几乎所有样本都有（颗粒吸附水），**不算污染、不影响评级**。
**纯度码在 v7 较 v6 有更新**，用谱前必须核当版码。混合物的纯度评定目标是
"该确切混合物"本身，非故意污染才降级。

## 3. 测量副作用与伪影（用谱前排查清单）

1. **残余大气特征**：多数 Nicolet 样本在吹扫（除 H₂O/CO₂）样品仓测量，
   残余水汽/CO₂ 弱带仍可见（fig 3）；低温/有机样本在外部仓测量，残余更重。
2. **有机污染**：主影响 ~3.4 µm 区；也使 UV→IR 全程变暗（非线性，少量暗
   物质大影响）。定量工作（光学常数反演）必须评估。
3. **ASD 级次滤光片伪影**：0.582–0.628 µm（灯在光亮颗粒上的 glint）；
   严重的谱该区已置 deleted channel，轻的不在元数据标注——**ASD 谱该区
   谨慎使用**。
4. **ASD 三探测器拼接 offset**：第一/三探测器反射率水平向中间探测器线性
   外推校正（Kokaly 2011 方法，splib06/07 同）。
5. **Spectralon 白参考更新**：splib07a 的 ASD 绝对反射率转换用更新后的
   参考板谱（fig 2）——**v6 与 v7 的 AREF 水平不可直接混用**。
6. **deleted channel 值 = −1.23×10³⁴**（SPECPR 坏带标记）；解析器必须过滤。
7. **几何**：Nicolet = 双锥（biconical，进出最大 60°、相位角 ~60°）；ASD
   实验室 = 入射 ~20°/出射 ~30°、方位 90°；ASD 野外 = HCRF（半球-锥形
   反射因子，Schaepman-Strub 2006 术语）。跨仪器带位对比注意几何差异。
8. **Beckman 波长漂移**：库评估发现部分 Beckman 谱与其他仪器波长不符，
   强特征区（尤其 ~1.4 µm）被置 deleted channel，少数整条删除。**被编辑
   的 Beckman 谱清单（Appendix 1 §VIII）**：GDS4 Illite 1.3635–1.4335、
   HS146.3B Muscovite 1.3935–1.4385+0.4091、HS286.3B Anthophyllite
   1.365–1.433、HS167.3B Lepidolite 1.3635–1.4335、HS103.3B Microcline
   2.0–3.1、STx-1 Montmorillonite 2.05–3.1、HS482.3B Stilbite 0.7–1.5、
   WS681 Vermiculite 1.3–1.5、HS193.3B Chabazite 混合 0.859–1.5985 µm。
   **NIC4 谱端部截断极常见**（橄榄石系列 <2.079 或 >148 µm 等 30+ 条，
   Appendix 1 §VIII.2）——NIC4 短波端 ~1.35–2.1 µm 截断在库中普遍存在，
   用 NIC4 1.4/1.9 µm 区前查该清单。

## 4. 波长精度与带通（定量引用口径）

- **Beckman**：钬玻璃（可见）校准；SNR 目标 ≥500（低端略降）。
- **ASD**：SRM 2035 / CG5121 / Mylar 透射标定（Kokaly 2011）；VNIR 带通
  二次曲线 min 3.4 nm @ 0.696 µm，端部 8.7 nm @ 0.35 / 7.4 nm @ 1.0 µm；
  SWIR I/II 变化小；年校准后谱以三次样条插回标准 2151 通道（1 nm，
  0.35–2.5 µm）；波长与带通记录存在 splib07a 文件头部。
- **Nicolet 6700**：聚苯乙烯膜年检，波长精度 0.23 cm⁻¹ @ 3060 cm⁻¹、
  0.20 @ 1601、0.08 @ 1028；叶腊石标样窄带三仪器交叉核实。
- **AVIRIS**：JPL 定标。
- 无误差棒的 FTIR/ASD 谱：用通道间变化估计精度。

## 5. 元数据模板字段语义（Appendix 3，化学全字段规则的官方依据）

`DOCUMENTATION_FORMAT: MINERAL` 模板字段（HTML 内 keyword: value /
keyword…end_keyword 结构）：

- 标识：TITLE / SAMPLE_ID / MINERAL_TYPE / MINERAL / **FORMULA +
  FORMULA_HTML（库给参考分子式）**
- 产地：COLLECTION_LOCALITY / LATITUDE / LONGITUDE / DATUM
- 流转：ORIGINAL_DONOR / CURRENT_SAMPLE_LOCATION /
  ULTIMATE_SAMPLE_LOCATION
- SAMPLE_DESCRIPTION…END_SAMPLE_DESCRIPTION（含 IMAGE_OF_SAMPLE
  照片链接，矿物照片无标尺时 8 µm/像素）
- **XRD_ANALYSIS…END_XRD_ANALYSIS**（物相鉴定、混层比例——IMt-1 实锤层）
- **COMPOSITIONAL_ANALYSIS_TYPE**：XRF / EPMA / ICP(Trace) / WChem / None
- COMPOSITION 表官方列序：SiO₂ TiO₂ Al₂O₃ Cr₂O₃ V₂O₃ Fe₂O₃ FeO NiO MnO
  MgO SrO ZnO BaO CaO Li₂O Na₂O K₂O P₂O₅ … Cl F S SO₃ CO₂ **H₂O⁺ H₂O⁻
  H₂O LOI** Total **O=Cl,F,S（卤素氧校正）New Total**——"全字段
  一项不能省"的完整清单即此表；Li₂O 在官方模板中（欠填 bal>0 的嫌疑项）。
- COMPOSITION_TRACE（微量元素，ppm）
- COMPOSITION_DISCUSSION / MICROSCOPIC_EXAMINATION /
  SPECTROSCOPIC_DISCUSSION（谱学讨论，常含"哪些带不属于本矿物"的判断）
- **SPECTRAL_PURITY: 1_2_3_4_** = 四段波长 0.2–3 / 1.5–6 / 6–25 /
  20–150 µm 各一位纯度码

MIXTURE 模板（Soils/Rocks/矿物混合物 + Coatings）：**MIXTURE_TYPE =
Areal / Intimate / Coating / Molecular**，其余字段同构。

## 6. splib07a 相对 splib06a 的变化（Appendix 1）

- 新增 >1000 条测量：矿物粒级系列、REE/镧系化合物、四大蛭石源、颜料、
  油污（Deepwater Horizon）、植物生化组分等；
- **纯度码与谱名串码均已更新**，旧版评级不可直接沿用；
- 样本描述有修正——**用谱前读当版 metadata**，不要凭旧印象；
- 原生格式 SPECPR；官方读取软件 SPECPR（命令行/宏）与 PRISM（IDL GUI）。

## 7. 常用缩写（Appendix 2 摘选）

adj/adj1/adj2 = 伪影去除尝试 · scaled Bk = 标度到 Beckman 反射率 ·
shft/shftd = 平移过 · syn = 合成 · pxl = 结晶差 · gs = 粒级 ·
HLsp = 重液分选 · acid trtd/HCL = 酸处理 · EPMA/ICP = 分析方法 ·
sm. ap. = 小孔径 · 1Md/2M1 等 = 云母多型 · um = µm。

## 与 skill 规则的对应关系

| 本文件节 | 对应的 skill 质量规则（三库同规） |
|---|---|
| §2 纯度码 + §5 模板字段 | 化学全字段 + 档案元数据交叉印证 |
| §3.8 Beckman 1.4µm 编辑清单 | 坏数据黑名单的官方层（与 band-specs.md 实测黑名单互补） |
| §1 RREF/NIC4 光损 + §3.7 几何 | 跨仪器带位对比口径（NIC4 vs BECK） |
| §3.6 deleted channel −1.23e34 | 包解析器坏带过滤（已实现） |
