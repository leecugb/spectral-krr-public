# -*- coding: utf-8 -*-
"""白云母/绿泥石结构式解析统一模块（2026-08-17 定版）。

把散落在 all_formulas_recompute.py / mica14_export.py / mica14_formula_audit.py /
chl18_export.py / 两个 cross_lib_rebuild.py 中的六份近似拷贝收敛为一处实现。
规程出处：usgs-splib skill references/structural-formula.md（云母六步模板 +
Fe 价态退化附录 + 恒等式识别 + 欠填分支）；chl13 定版（价态免疫定理）。

白云母：O=11 无水基（f=11/ΣO_氧化物，对未分析水免疫——H2O+ 的氧自带不入 ΣO）。
绿泥石：O10(OH)8 基，电荷归一 f=28/Σq_cation（绿泥石无层间水，OH=8 假设）。

fe_mode 三口径（价态分级 A=split 实测双价态 / B=fe3 全 Fe3+ 上限约定 / C=fe2 全 Fe2+）：
  'split'  Fe2O3→Fe3, FeO→Fe2
  'fe3'    全铁按 Fe3+（FeO 折算 0.5 Fe2O3）
  'fe2'    全铁按 Fe2+（Fe2O3 摩尔 ×2 —— 2026-08-17 修复：旧 mica 版 fe2 只读
           FeO 栏，全铁报 Fe2O3(T) 的样本会静默丢全部铁；mica14 未触发是因
           muscov_1/SR-JFM-071 恰好有 FeO 栏）

审计约定（出式前校验清单）：bal 与层电荷只是恒等式自洽（氧化物各自电价中性
+ f=11/ΣO 的必然结果），不作正确性证据；独立检验 = 式量核对 fw（白云母族
398.3±2%）+ 水量核算（OH 三分支）+ 位合理性（tet≤4、octa≈2±0.06、inter≤1）。
"""
from __future__ import annotations

import math

UPSTREAM_SOURCE = "my/structural_formula.py"
UPSTREAM_SHA256 = "66e097e5dc9d7f044931208182acaa6d2e8fa5dfbea1eefd8a3281f4f358737f"


def _validate_chemistry(values):
    """Reject nonnumeric, nonfinite and negative analyses instead of coercing them."""
    if not isinstance(values, dict) or not values:
        raise ValueError("chemistry must be a nonempty dict")
    for key, value in values.items():
        if value is None:
            continue
        if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError(f"nonfinite or nonnumeric chemical value: {key}")
        if value < 0:
            raise ValueError(f"negative chemical value: {key}")


def _nonnegative(value, name):
    if value is not None and (not isinstance(value, (int, float))
                              or not math.isfinite(float(value)) or value < 0):
        raise ValueError(f"invalid {name}: {value!r}")
    return value

# 统一分子量表（唯一来源；取 mica14 高精度值。旧 chl18 用 MgO 40.3040/CaO 56.0770，
# 统一后 apfu 在 ~1e-4 量级移动，chl18_formula.csv 重生成属预期）
MW = {'SiO2': 60.0843, 'TiO2': 79.8658, 'Al2O3': 101.9613, 'Fe2O3': 159.6880,
      'FeO': 71.8440, 'MnO': 70.9374, 'MgO': 40.3044, 'CaO': 56.0774,
      'Na2O': 61.9789, 'K2O': 94.1960, 'P2O5': 141.9445, 'F': 18.9984,
      'H2O': 18.0153, 'SrO': 103.6194, 'Cr2O3': 151.9904, 'BaO': 153.3264,
      'NiO': 74.6924, 'Cl': 35.4530}

# 原子量（式量核对用）
AM = {'Si': 28.0855, 'Al': 26.9815, 'Fe': 55.8450, 'Mg': 24.3050, 'Ti': 47.8670,
      'Mn': 54.9380, 'K': 39.0983, 'Na': 22.9898, 'Ca': 40.0780, 'Sr': 87.6200,
      'Ba': 137.3270, 'Cr': 51.9961, 'Ni': 58.6934, 'O': 15.9994, 'H': 1.0079,
      'F': 18.9984, 'Cl': 35.4530}

# 白云母入式氧化物（P2O5/CO2/H2O-/Cr2O3/NiO/ZnO/LOI/Total 一律判据剔除，见 audit 三分类）
_MICA_FEED = [('SiO2', 'Si', 1, 2), ('TiO2', 'Ti', 1, 2), ('Al2O3', 'Al', 2, 3),
              ('MnO', 'Mn', 1, 1), ('MgO', 'Mg', 1, 1), ('CaO', 'Ca', 1, 1),
              ('SrO', 'Sr', 1, 1), ('BaO', 'Ba', 1, 1), ('Na2O', 'Na', 2, 1),
              ('K2O', 'K', 2, 1)]

# 绿泥石入式氧化物（层间 Ca/Na/K 应 ~0，非零 = 杂质指示；Cr/Ni 入八面体小量）
_CHL_FEED = [('SiO2', 'Si', 1), ('TiO2', 'Ti', 1), ('Al2O3', 'Al', 2),
             ('MnO', 'Mn', 1), ('MgO', 'Mg', 1), ('CaO', 'Ca', 1),
             ('Na2O', 'Na', 2), ('K2O', 'K', 2), ('Cr2O3', 'Cr', 2),
             ('NiO', 'Ni', 1)]

_FE_CHARGE = {'Fe2': 2, 'Fe3': 3}


def _iron_moles(chem, fe_mode, moles, o_charge):
    """把 Fe 对按价态口径累入 moles；o_charge 累加 O=11 基的氧贡献（云母用）。"""
    fe2o3, feo = chem.get('Fe2O3'), chem.get('FeO')
    if fe_mode == 'split':
        if fe2o3:
            moles['Fe3'] = moles.get('Fe3', 0.0) + fe2o3 / MW['Fe2O3'] * 2
            o_charge += fe2o3 / MW['Fe2O3'] * 3
        if feo:
            moles['Fe2'] = moles.get('Fe2', 0.0) + feo / MW['FeO']
            o_charge += feo / MW['FeO']
    elif fe_mode == 'fe3':
        if fe2o3:
            moles['Fe3'] = moles.get('Fe3', 0.0) + fe2o3 / MW['Fe2O3'] * 2
            o_charge += fe2o3 / MW['Fe2O3'] * 3
        if feo:  # FeO 折算 0.5 Fe2O3
            moles['Fe3'] = moles.get('Fe3', 0.0) + feo / MW['FeO']
            o_charge += feo / MW['FeO']
    elif fe_mode == 'fe2':
        if feo:
            moles['Fe2'] = moles.get('Fe2', 0.0) + feo / MW['FeO']
            o_charge += feo / MW['FeO']
        if fe2o3:  # 全 Fe2+：Fe2O3 摩尔 ×2（旧版静默丢铁 bug 的修复点）
            moles['Fe2'] = moles.get('Fe2', 0.0) + fe2o3 / MW['Fe2O3'] * 2
            o_charge += fe2o3 / MW['Fe2O3'] * 3
    else:
        raise ValueError(f'unknown fe_mode: {fe_mode!r} (split/fe3/fe2)')
    return o_charge


def mica_formula(chem: dict, fe_mode: str, f_wt: float | None = None,
                 cl_wt: float | None = None, h2o_wt: float | None = None) -> dict:
    """白云母族结构式（O=11 无水基）。

    chem: 氧化物 wt% dict（全字段原样传入即可，FEED 白名单外的字段自动判据剔除）。
    f_wt/cl_wt: F/Cl wt%（OH 位阴离子）；h2o_wt: H2O+ wt%（结构水裁决用）。
    返回 dict 含 apfu、位和、OH 三分支、bal、式量 fw、QC 标记、formula 字符串。
    """
    _validate_chemistry(chem)
    _nonnegative(f_wt, "F wt%")
    _nonnegative(cl_wt, "Cl wt%")
    _nonnegative(h2o_wt, "H2O wt%")
    moles, O = {}, 0.0
    for ox, el, nc, no in _MICA_FEED:
        if chem.get(ox):
            moles[el] = moles.get(el, 0.0) + chem[ox] / MW[ox] * nc
            O += chem[ox] / MW[ox] * no
    O = _iron_moles(chem, fe_mode, moles, O)
    if O <= 0:
        raise ValueError("mica normalization requires positive oxygen-equivalent content")
    f = 11.0 / O
    ap = {k: v * f for k, v in moles.items()}
    Si = ap.get('Si', 0.0)
    AlIV = max(0.0, 4.0 - Si)
    AlVI = ap.get('Al', 0.0) - AlIV
    octa = (AlVI + ap.get('Fe3', 0) + ap.get('Fe2', 0) + ap.get('Mg', 0)
            + ap.get('Ti', 0) + ap.get('Mn', 0))
    inter = (ap.get('K', 0) + ap.get('Na', 0) + ap.get('Ca', 0)
             + ap.get('Sr', 0) + ap.get('Ba', 0))
    # OH 位：F/Cl 先入位（等电价置换 OH-），再三分支水裁决
    Fap = (f_wt / MW['F'] * f) if f_wt else 0.0
    Clap = (cl_wt / MW['Cl'] * f) if cl_wt else 0.0
    OH, OH_src, nH2O = 2.0 - Fap - Clap, \
        'constrained(OH+F+Cl=2)' if Clap else 'constrained(OH+F=2)', 0.0
    if h2o_wt:
        H_full = 2 * (h2o_wt / MW['H2O']) * f
        if H_full - OH > 0.02:
            nH2O = (H_full - OH) / 2          # 盈余 → ·nH2O（H3O+ 裁决见规程第 5 步）
        elif OH - H_full > 0.02:
            OH, OH_src = H_full, 'measured(deficit)'   # 欠填：按实记，不得强制充平
    else:
        OH_src = 'assumed(2.00,no-H2O-analysis)'
    q = (4 * Si + 3 * AlIV + 3 * AlVI + 3 * ap.get('Fe3', 0)
         + 2 * (ap.get('Fe2', 0) + ap.get('Mg', 0) + ap.get('Mn', 0))
         + 4 * ap.get('Ti', 0) + ap.get('K', 0) + ap.get('Na', 0)
         + 2 * (ap.get('Ca', 0) + ap.get('Sr', 0) + ap.get('Ba', 0)))
    bal = q - (20.0 + OH + Fap + Clap)   # 阴离子按实际 OH/F/Cl 计，非恒等 22
    # 式量核对（独立检验①）
    fw = (sum(ap.get(e, 0) * AM[e] for e in ('Si', 'Al', 'Mg', 'Ti', 'Mn', 'K',
                                             'Na', 'Ca', 'Sr', 'Ba'))
          + (ap.get('Fe3', 0) + ap.get('Fe2', 0)) * AM['Fe']
          + 10 * AM['O'] + OH * (AM['O'] + AM['H'])
          + Fap * AM['F'] + Clap * AM['Cl'] + nH2O * MW['H2O'])
    qc = {
        'tet_ok': -0.02 <= Si <= 4.02 and -0.02 <= AlIV <= 4.02,
        'oct_ok': abs(octa - 2.0) <= 0.06,              # 二八面体
        'inter_ok': inter <= 1.02,
        'fw_ok': abs(fw / 398.31 - 1) <= 0.02,          # 白云母族参考式量
    }
    out = dict(Si=Si, AlIV=AlIV, AlVI=AlVI, Fe3=ap.get('Fe3', 0),
               Fe2=ap.get('Fe2', 0), Mg=ap.get('Mg', 0), Ti=ap.get('Ti', 0),
               Mn=ap.get('Mn', 0), K=ap.get('K', 0), Na=ap.get('Na', 0),
               Ca=ap.get('Ca', 0), Sr=ap.get('Sr', 0), Ba=ap.get('Ba', 0),
               octa=octa, inter=inter, OH=OH, F=Fap, Cl=Clap, nH2O=nH2O,
               bal=bal, f=f, OH_src=OH_src, fw=fw, qc=qc)
    out['formula'] = render_mica(out)
    return out


def render_mica(d: dict) -> str:
    """(K..)(Al..)(Si..)O10[(OH)..F..]·nH2O 文本式。"""
    interlayer = f"(K{d['K']:.2f}Na{d['Na']:.2f}Ca{d['Ca']:.2f}"
    if d.get('Sr'):
        interlayer += f"Sr{d['Sr']:.2f}"
    if d.get('Ba'):
        interlayer += f"Ba{d['Ba']:.2f}"
    interlayer += f"){d['inter']:.2f}"
    s = (interlayer +
         f"(Al{d['AlVI']:.2f}Fe3+{d['Fe3']:.2f}Fe2+{d['Fe2']:.2f}"
         f"Mg{d['Mg']:.2f}Ti{d['Ti']:.2f}){d['octa']:.2f}"
         f"(Si{d['Si']:.2f}Al{d['AlIV']:.2f})O10"
         f"[(OH){d['OH']:.2f}F{d['F']:.2f}]")
    if d.get('Cl'):
        s = s[:-1] + f"Cl{d['Cl']:.2f}]"
    if d.get('nH2O'):
        s += f"·{d['nH2O']:.2f}H2O"
    return s


def chlorite_formula(ox: dict, fe_mode: str) -> dict:
    """绿泥石结构式（O10(OH)8 基，电荷归一 f=28/Σq）。

    与云母的 O 基归一不同：电荷基对未分析水/LOI 天然免疫，但 f 随 Fe 价态
    口径变化。价态免疫的精确范围（2026-08-17 量化，CLI101 型化学）：
    - 严格免疫：NNLS 解混（原始摩尔，无 f）与 Fe/Mg 比（f 精确相消）；
    - 近似免疫：闭集 xAl/xFe/xMg 因四面体校正项 AlIV=4−f·n_Si 非比例缩放，
      xAl 漂移 ≤0.013，M1 带位散布 ≤0.62 nm < LOO 地板 1.00 nm——
      对带位建模无实际影响，但"严格不变"只对 NNLS/摩尔比成立。
    """
    _validate_chemistry(ox)
    moles = {}
    for oxk, el, nc in _CHL_FEED:
        if ox.get(oxk):
            moles[el] = moles.get(el, 0.0) + ox[oxk] / MW[oxk] * nc
    _iron_moles(ox, fe_mode, moles, 0.0)
    q = (4 * moles.get('Si', 0) + 4 * moles.get('Ti', 0) + 3 * moles.get('Al', 0)
         + 3 * moles.get('Fe3', 0)
         + 2 * (moles.get('Fe2', 0) + moles.get('Mg', 0) + moles.get('Mn', 0)
                + moles.get('Ca', 0) + moles.get('Ni', 0))
         + moles.get('Na', 0) + moles.get('K', 0) + 3 * moles.get('Cr', 0))
    if q <= 0:
        raise ValueError("chlorite normalization requires positive cation charge")
    f = 28.0 / q
    c = {k: v * f for k, v in moles.items()}
    Si = c.get('Si', 0.0)
    AlIV = max(4.0 - Si, 0.0)
    AlVI = c.get('Al', 0.0) - AlIV
    Fe2, Fe3 = c.get('Fe2', 0.0), c.get('Fe3', 0.0)
    Mg, Mn, Ti = c.get('Mg', 0.0), c.get('Mn', 0.0), c.get('Ti', 0.0)
    CrNi = c.get('Cr', 0.0) + c.get('Ni', 0.0)
    octa = AlVI + Fe2 + Fe3 + Mg + Mn + Ti + CrNi
    S = AlVI + Fe2 + Fe3 + Mg      # 八面体闭集（Mn/Ti/CrNi 小量入 vac 残差）
    if S <= 0:
        raise ValueError("chlorite closed-set denominator must be positive")
    out = dict(f=f, Si=Si, AlIV=AlIV, AlVI=AlVI, Fe2=Fe2, Fe3=Fe3, Mg=Mg,
               Mn=Mn, Ti=Ti, CrNi=CrNi, octa=octa, vac=6.0 - octa,
               inter=c.get('Ca', 0.0) + c.get('Na', 0.0) + c.get('K', 0.0),
               Ca=c.get('Ca', 0.0), Na=c.get('Na', 0.0), K=c.get('K', 0.0),
               xAl=AlVI / S, xFe=(Fe2 + Fe3) / S, xMg=Mg / S, xAltet=AlIV / 4)
    return out


def chlorite_from_apfu(ap: dict) -> dict:
    """探针 apfu（O10(OH)8 基已知）→ 同构 dict（全 Fe2+ 惯例）。"""
    _validate_chemistry(ap)
    Si = ap['Si']
    AlIV = max(4.0 - Si, 0.0)
    AlVI = ap['Al'] - AlIV
    Fe, Mg = ap.get('Fe', 0.0), ap.get('Mg', 0.0)
    Mn, Ti, CrNi = ap.get('Mn', 0.0), ap.get('Ti', 0.0), ap.get('Cr', 0.0)
    octa = AlVI + Fe + Mg + Mn + Ti + CrNi
    S = AlVI + Fe + Mg
    if S <= 0:
        raise ValueError("chlorite apfu closed-set denominator must be positive")
    return dict(f=1.0, Si=Si, AlIV=AlIV, AlVI=AlVI, Fe2=Fe, Fe3=0.0, Mg=Mg,
                Mn=Mn, Ti=Ti, CrNi=CrNi, octa=octa, vac=6.0 - octa, inter=0.0,
                Ca=0.0, Na=0.0, K=0.0,
                xAl=AlVI / S, xFe=Fe / S, xMg=Mg / S, xAltet=AlIV / 4)


# ---- 解混管线用的阳离子向量（取代 cross_lib_rebuild 内联拷贝）----

def mica_cations5(ox: dict) -> list[float]:
    """白云母 3EM 解混向量 [K, Mg, Fe_tot, Al, Si]，O10(OH)2÷7 归一。
    全铁合并（价态在 ÷7 归一下对端元分数无影响）。"""
    _validate_chemistry(ox)
    v = [2 * ox.get('K2O', 0) / MW['K2O'], ox.get('MgO', 0) / MW['MgO'],
         2 * ox.get('Fe2O3', 0) / MW['Fe2O3'] + ox.get('FeO', 0) / MW['FeO'],
         2 * ox.get('Al2O3', 0) / MW['Al2O3'], ox.get('SiO2', 0) / MW['SiO2']]
    s = sum(v)
    if s <= 0:
        raise ValueError("mica cation vector must have positive content")
    return [x * 7.0 / s for x in v]


def chlorite_cations4(ox: dict) -> list[float]:
    """绿泥石 3EM NNLS 解混向量 [Si, Al, Fe_tot, Mg]（未归一，NNLS 后归一）。"""
    _validate_chemistry(ox)
    values = [ox.get('SiO2', 0) / MW['SiO2'], 2 * ox.get('Al2O3', 0) / MW['Al2O3'],
              2 * ox.get('Fe2O3', 0) / MW['Fe2O3'] + ox.get('FeO', 0) / MW['FeO'],
              ox.get('MgO', 0) / MW['MgO']]
    if not any(value > 0 for value in values):
        raise ValueError("chlorite cation vector must have positive content")
    return values
