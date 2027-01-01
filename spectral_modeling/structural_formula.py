# -*- coding: utf-8 -*-
"""Calculate mica and chlorite structural formulae using the shared USGS protocol. Normalize
white mica to 11 anhydrous oxygen equivalents and chlorite to 28 positive charges on
O10(OH)8. Keep iron valence assumptions explicit. Check formula mass and preserve
underfilled sites."""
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

# Use the mica14 molecular masses. The legacy chl18 values for MgO and CaO were 40.3040 and 56.0770.
# Expect shifts near 1e-4 apfu when regenerating chl18_formula.csv.
MW = {'SiO2': 60.0843, 'TiO2': 79.8658, 'Al2O3': 101.9613, 'Fe2O3': 159.6880,
      'FeO': 71.8440, 'MnO': 70.9374, 'MgO': 40.3044, 'CaO': 56.0774,
      'Na2O': 61.9789, 'K2O': 94.1960, 'P2O5': 141.9445, 'F': 18.9984,
      'H2O': 18.0153, 'SrO': 103.6194, 'Cr2O3': 151.9904, 'BaO': 153.3264,
      'NiO': 74.6924, 'Cl': 35.4530}

# Atomic masses for the formula mass check.
AM = {'Si': 28.0855, 'Al': 26.9815, 'Fe': 55.8450, 'Mg': 24.3050, 'Ti': 47.8670,
      'Mn': 54.9380, 'K': 39.0983, 'Na': 22.9898, 'Ca': 40.0780, 'Sr': 87.6200,
      'Ba': 137.3270, 'Cr': 51.9961, 'Ni': 58.6934, 'O': 15.9994, 'H': 1.0079,
      'F': 18.9984, 'Cl': 35.4530}

# Mica oxide inputs exclude P2O5, CO2, H2O-, Cr2O3, NiO, ZnO, LOI and totals.
_MICA_FEED = [('SiO2', 'Si', 1, 2), ('TiO2', 'Ti', 1, 2), ('Al2O3', 'Al', 2, 3),
              ('MnO', 'Mn', 1, 1), ('MgO', 'Mg', 1, 1), ('CaO', 'Ca', 1, 1),
              ('SrO', 'Sr', 1, 1), ('BaO', 'Ba', 1, 1), ('Na2O', 'Na', 2, 1),
              ('K2O', 'K', 2, 1)]

# Chlorite interlayer Ca, Na and K should approach zero. Higher values suggest impurities. Minor Cr and Ni enter octahedral sites.
_CHL_FEED = [('SiO2', 'Si', 1), ('TiO2', 'Ti', 1), ('Al2O3', 'Al', 2),
             ('MnO', 'Mn', 1), ('MgO', 'Mg', 1), ('CaO', 'Ca', 1),
             ('Na2O', 'Na', 2), ('K2O', 'K', 2), ('Cr2O3', 'Cr', 2),
             ('NiO', 'Ni', 1)]

_FE_CHARGE = {'Fe2': 2, 'Fe3': 3}


def _iron_moles(chem, fe_mode, moles, o_charge):
    """Add iron under the selected valence convention and track its oxygen contribution for
    mica."""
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
        if feo:  # Convert one mole of FeO to half a mole of Fe2O3.
            moles['Fe3'] = moles.get('Fe3', 0.0) + feo / MW['FeO']
            o_charge += feo / MW['FeO']
    elif fe_mode == 'fe2':
        if feo:
            moles['Fe2'] = moles.get('Fe2', 0.0) + feo / MW['FeO']
            o_charge += feo / MW['FeO']
        if fe2o3:  # Count two moles of Fe per mole of Fe2O3 under the all-ferrous convention.
            moles['Fe2'] = moles.get('Fe2', 0.0) + fe2o3 / MW['Fe2O3'] * 2
            o_charge += fe2o3 / MW['Fe2O3'] * 3
    else:
        raise ValueError(f'unknown fe_mode: {fe_mode!r} (split/fe3/fe2)')
    return o_charge


def mica_formula(chem: dict, fe_mode: str, f_wt: float | None = None,
                 cl_wt: float | None = None, h2o_wt: float | None = None) -> dict:
    """Calculate white mica on an anhydrous O=11 basis from oxide weight percentages. Include
    only accepted oxides."""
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
    # Assign F and Cl to OH sites first, then choose among the three water cases.
    Fap = (f_wt / MW['F'] * f) if f_wt else 0.0
    Clap = (cl_wt / MW['Cl'] * f) if cl_wt else 0.0
    OH, OH_src, nH2O = 2.0 - Fap - Clap, \
        'constrained(OH+F+Cl=2)' if Clap else 'constrained(OH+F=2)', 0.0
    if h2o_wt:
        H_full = 2 * (h2o_wt / MW['H2O']) * f
        if H_full - OH > 0.02:
            nH2O = (H_full - OH) / 2          # Assign excess to hydration water. See step 5 for hydronium.
        elif OH - H_full > 0.02:
            OH, OH_src = H_full, 'measured(deficit)'   # Record the observed vacancy without forcing site closure.
    else:
        OH_src = 'assumed(2.00,no-H2O-analysis)'
    q = (4 * Si + 3 * AlIV + 3 * AlVI + 3 * ap.get('Fe3', 0)
         + 2 * (ap.get('Fe2', 0) + ap.get('Mg', 0) + ap.get('Mn', 0))
         + 4 * ap.get('Ti', 0) + ap.get('K', 0) + ap.get('Na', 0)
         + 2 * (ap.get('Ca', 0) + ap.get('Sr', 0) + ap.get('Ba', 0)))
    bal = q - (20.0 + OH + Fap + Clap)   # Compute anion charge from the actual OH, F and Cl occupancies.
    # Perform the independent formula mass check.
    fw = (sum(ap.get(e, 0) * AM[e] for e in ('Si', 'Al', 'Mg', 'Ti', 'Mn', 'K',
                                             'Na', 'Ca', 'Sr', 'Ba'))
          + (ap.get('Fe3', 0) + ap.get('Fe2', 0)) * AM['Fe']
          + 10 * AM['O'] + OH * (AM['O'] + AM['H'])
          + Fap * AM['F'] + Clap * AM['Cl'] + nH2O * MW['H2O'])
    qc = {
        'tet_ok': -0.02 <= Si <= 4.02 and -0.02 <= AlIV <= 4.02,
        'oct_ok': abs(octa - 2.0) <= 0.06,              # Dioctahedral sites.
        'inter_ok': inter <= 1.02,
        'fw_ok': abs(fw / 398.31 - 1) <= 0.02,          # Reference mass for white mica.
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
    """Render the mica formula with OH, F, Cl and hydration water."""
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
    """Normalize chlorite cation charges to 28 on O10(OH)8. The assumed OH content is fixed, so
    unmeasured water and ignition loss do not enter the normalization."""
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
    S = AlVI + Fe2 + Fe3 + Mg      # Close the octahedral balance and include trace Mn, Ti, Cr and Ni in the vacancy residual.
    if S <= 0:
        raise ValueError("chlorite closed-set denominator must be positive")
    out = dict(f=f, Si=Si, AlIV=AlIV, AlVI=AlVI, Fe2=Fe2, Fe3=Fe3, Mg=Mg,
               Mn=Mn, Ti=Ti, CrNi=CrNi, octa=octa, vac=6.0 - octa,
               inter=c.get('Ca', 0.0) + c.get('Na', 0.0) + c.get('K', 0.0),
               Ca=c.get('Ca', 0.0), Na=c.get('Na', 0.0), K=c.get('K', 0.0),
               xAl=AlVI / S, xFe=(Fe2 + Fe3) / S, xMg=Mg / S, xAltet=AlIV / 4)
    return out


def chlorite_from_apfu(ap: dict) -> dict:
    """Convert microprobe apfu on O10(OH)8 using the all-ferrous convention."""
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


# Cation vectors shared by the unmixing routines.

def mica_cations5(ox: dict) -> list[float]:
    """Return the white mica three-endmember vector [K, Mg, total Fe, Al, Si] on the
    seven-cation scale."""
    _validate_chemistry(ox)
    v = [2 * ox.get('K2O', 0) / MW['K2O'], ox.get('MgO', 0) / MW['MgO'],
         2 * ox.get('Fe2O3', 0) / MW['Fe2O3'] + ox.get('FeO', 0) / MW['FeO'],
         2 * ox.get('Al2O3', 0) / MW['Al2O3'], ox.get('SiO2', 0) / MW['SiO2']]
    s = sum(v)
    if s <= 0:
        raise ValueError("mica cation vector must have positive content")
    return [x * 7.0 / s for x in v]


def chlorite_cations4(ox: dict) -> list[float]:
    """Return unnormalized chlorite [Si, Al, total Fe, Mg] for normalization after nonnegative
    least squares."""
    _validate_chemistry(ox)
    values = [ox.get('SiO2', 0) / MW['SiO2'], 2 * ox.get('Al2O3', 0) / MW['Al2O3'],
              2 * ox.get('Fe2O3', 0) / MW['Fe2O3'] + ox.get('FeO', 0) / MW['FeO'],
              ox.get('MgO', 0) / MW['MgO']]
    if not any(value > 0 for value in values):
        raise ValueError("chlorite cation vector must have positive content")
    return values
