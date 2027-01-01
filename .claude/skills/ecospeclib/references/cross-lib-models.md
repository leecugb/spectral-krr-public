# 跨库统一标定模型（三库共享）

适用：`usgs-splib` / `ecospeclib` / `relab`。
绿泥石 Pos2250 与白云母 Pos2200 的 **n=12 三库统一定版**（2026-08-11），及 2026-08-18 复核的闭集 x 口径姊妹模型。
（master：`my/skill_shared/cross-lib-models.md`；副本由 `my/sync_skills.py` 同步。完整推导与回归数值存档见同目录 `band-specs.md`。）

## 0. 端元解混通用约定（2026-08-11 用户定版）

- wt% → 摩尔量；**全 Fe 视为 Fe²⁺**：`n(Fe) = 2·Fe2O3/159.688 + FeO/71.844`，Fe³⁺ 不建独立端元；云母/绿泥石同此口径。
- **绿泥石**：O₁₀(OH)₈ **10 阳离子基**（勿误用云母 ÷7 基）；Clinochlore/Daphnite/Amesite-Mg 三端元，Si/Al/Fe/Mg 四元摩尔，**无约束 NNLS（摩尔/100 g）后归一**。ECO 绿泥石化学为探针结构式（apfu），直接解混。
- **白云母**：Muscovite/Celadonite-Mg/Fe-Celadonite 三端元，K/Mg/Fe/Al/Si 五元，O10(OH)2 基准 ÷7，**sum=1 硬约束**（NNLS 权重 w=1e4 极限；早先 w=5 软约束版本的系数差异即由此来）。
- 结构式自算规程见 `structural-formula.md`。

## 1. 绿泥石 Pos2250 三端元模型（n=12 定版）

```
Pos2250_CR = +0.1444·Daph% + 0.1038·Ames% + 2244.7
等价有效带位: Clin 2244.7 / Daph 2259.2 / Ames 2255.1 nm
R² = 0.875, RMSE = 1.38 nm, LOOCV = 1.97 nm
口径: CR, window=(2.20, 2.30), valid=(2.24, 2.27)
锚点: USGS GDS159/SMR-13/GDS158/SC-CCa-1/GDS157 + ECO ps-12c/e/a/f + clinochl_2
      + RELAB BUR-1340/c1sr59 + WAR-1924/c1sr68 (bdr3)
```

- **盲测证据**：WAR-1924 +0.9 nm ✅；BUR-1340 +3.4 nm ⚠️（Clin=86% 极镁端稀疏区，入模后残差 +1.9 nm，起 Clin 端锚定作用）；clinochl_2 历史盲测 −1.5 nm；ps-12f 剔除盲测 +0.1 nm。
- **共线警告**：Daph–Ames r≈0.86，boot95 Daph [−0.01, +0.26]、Ames [−0.14, +0.33] 均贴 0，c0 [2242.8, 2246.3]——只能作 ±2 nm 插值预测，**单个有效带位不得当物理常数引用**。
- **黑名单**：NMNH83369/clinochlore_1（同一样品，浅平顶带 CR 拖尾假象，跨仪器复现；**raw 口径可信**：ECO 2248.9 / USGS 2246.5 nm）、SMR-14（Prochlorite 结构异常，残差 −12.6 nm 单独标注）、beckman 4 nm 采样在低铁样本 edge_pinned、高铁端跨仪器偏差 ~4 nm。
- **ECO 解混基准**（NNLS 后归一，可复现）：ps-12c 84.5/11.3/4.2；ps-12e 71.7/13.6/14.7；ps-12a 33.6/38.7/27.7；ps-12f 0/67.0/33.0；clinochl_2 32.5/40.3/27.2；clinochlore_1 95.8/4.2/0。
- **存档系数未能逐位复现**：旧 n=10 存档 +0.0745/+0.2238/2243.6（中间脚本散佚；共线下系数对分数微差敏感，RMSE 1.31 / LOOCV 2.01 一致）。复现基准管线（外部参考）`chlorite2250_cross_lib_rebuild.py`：一条命令全链（带位→解混→回归→CI→图），n=10 复现 +0.1334/+0.1482/2244.0，R²=0.900。端到端方法范例（外部参考）`chlorite_model_rebuild.py` + `notes\16-绿泥石光谱建模技术文档.md`（4EM 秩分析→3EM-NNLS→无截距混合回归→bootstrap CI/LOsO；**秩亏端元集上 NNLS 点估计不可单独报告，可识别性分析先行**）。
- 图（外部存档）：`chlorite2250_endmember_fit_n12.png`。

## 2. 白云母 Pos2200 三端元模型（n=12 定版）

```
Pos2200_CR = +0.693·Cel% + 0.653·FeCel% + 2193.0
等价有效带位: Musc 2193.0 / Cel 2262.3 / FeCel 2258.3 nm
R² = 0.880, RMSE = 2.28 nm, LOOCV = 3.28 nm
口径: CR, window=(2.10, 2.30), valid=(2.19, 2.23)，12/12 reliable
锚点: USGS GDS108/111/113/114/116/117/118/119/120 (NIC4) + ECO muscov_1/muscov_2 (TIR coarse)
      + RELAB SR-JFM-071/c1sr71 (bdr3)
实用简化版: pos = +0.730·FeCel% + 2192.8  (R²=0.862, RMSE=2.44, 几乎不损失精度)
```

- **解混限定**：不含 Na（paragonite 置换）、K-亏损（全体样本 K 残差系统 0.10~0.15/7cat，伊利化未建模）、Ti/Mn。绝对残差 Al/Si≤0.10、Fe/Mg≤0.12 良好；相对 rms 18–50% 是 Mg 趋零的度量假象，勿用。
- **盲测证据**：SR-JFM-071 入模前盲测 +0.9 nm（预测 2199.8 / 实测 2200.6），入模残差 +0.8 nm——第三库独立验证成立。
- **系数可信度**（pairs bootstrap 5000）：FeCel 95%CI [+0.40, +0.84]/% 稳健；**Cel CI [−0.79, +1.72]/% 含 0 不可信**（Cel 全库仅 0–4%，无 Mg 端展布）；c0 CI [2190.6, 2196.0] 稳健。
- **敏感样本**：muscov_2（残差 −5.0 nm，TiO2/MnO 未建模 + Fe 全 Fe2O3 口径）剔除后 R²=0.947 / RMSE=1.60 / LOOCV=2.15；GDS111/GDS116 正残差 +2.9/+3.5 nm。
- **适用区间**：FeCel ≤32% 内插，±2.5 nm；FeCel 有效带位 2258 为外推（数据最大 32%），不可当物理常数；方向合理（富铁端 (Fe,Mg)–OH 带 2250–2260 nm）。
- **适用对象限二八面体白云母族**（muscovite/celadonite/illite/glauconite）；**三八面体黑云母族（biotite/phlogopite/annite）不适用**（2026-08-11 用户指正）。
- **与原始谱标定的关系**：Al₂O₃ 负相关标定（斜率 −3.08 nm/wt%）是**原始谱口径**，本模型是 **CR 口径**，数值不可直接互换，两者互补。
- **RELAB 纯白云母**：SR-JFM-071（有化学，已入模）/ SH-SJG-047（无化学，2200.9 nm）/ XT-CMP-009（edge_pinned 剔除）；mineral_subtype 字段为空，靠 name 命中。
- 图（外部存档）：`mica2200_endmember_fit_n12.png`（n=11 版留档）。

## 3. 闭集 x 口径姊妹模型（2026-08-18 三库复核）

同集 n=12，`x_i = apfu_i/(AlVI+Fe+Mg)`、`xAltet = AlIV/4`（开发机脚本 `mica14_x4_model.py`，技术文档 `mica14_建模技术文档.md` §9）。

- **主引用 P3**：`pos = 2189.4·xAl + 2303.5·xFe + 2279.7·xMg`（R²=0.905 / LOO=2.73，端元语义）。
- **四变量 F4ni≡T1**：`pos = 2209.2 + 93.1·xFe + 92.7·xMg − 78.0·xAltet`（R²=0.930 / LOO=2.80）**只进敏感性段落**——xAltet 的 95%CI [−187, +49] 含 0、LOO 不改善，只报区间。
- **禁报错示范**：截距 + xAl + xFe + xMg + xAltet 五列**严格秩亏**（闭集恒等式 xAl≡1−xFe−xMg，bootstrap 全 NaN），不得拟合报系数；可识别 4 维空间只有 F4ni≡T1 一种。
- xAltet 唯一硬价值 = 伊利石结构外推（GDS4 盲测 −0.3 nm vs P3 +9.6 nm）；LoLO 显示其梯度全由 USGS 样本承载。

## 4. USGS 侧官方约束（DS1035, Kokaly et al. 2017）

跨库模型的 USGS 锚点全部走 NIC4，用前须知三条官方事实：

1. **NIC4 全部是 RREF 相对反射率**（不锈钢镜参考，光损致反射率水平偏低、吸收偏弱）；**带位不受影响**，但反射率水平不可与 AREF 谱直接比，跨仪器对比水平须用 scaled 版。
2. **NIC4 谱端部截断普遍**：短波端 ~1.35–2.1 µm 区 30+ 条被官方置 deleted channel（清单在 DS1035 Appendix 1 §VIII.2），用 NIC4 1.4/1.9 µm 区前必查。
3. **Beckman 9 条谱**的 1.4 µm 强特征区因波长漂移被官方置 deleted channel（含 GDS4、HS146.3B 白云母）。

清单与机理蒸馏见同目录 `splib07-ds1035.md`。
