"""Modern ECOSTRESS/ASTER spectral library reader.

Quick start::

    from ecospeclib import EcoLibrary

    lib = EcoLibrary('D:/ecospeclib-all')
    recs = lib.search('olivine', grain='coarse')      # all categories searched
    rec  = lib.get('olivine_10', grain='fine')        # exact sample match
    spec = lib.load(rec)                              # ascending µm, 0-1 reflectance
    feat = spec.absorption_feature(8.0, 12.0, valid=(9.0, 11.5))
    mgo  = lib.composition(rec, 'MgO')                # from ancillary file
"""
from .chemistry import (ANALYTES, ELEMENTS, fe_mg_ratio, parse_chemistry,
                        parse_chemistry_full, parse_formula)
from .core import EcoLibrary
from .groups import GROUPS, expand, group_of
from .models import Record, Spectrum

__all__ = ['EcoLibrary', 'Record', 'Spectrum', 'ANALYTES', 'ELEMENTS',
           'parse_chemistry', 'parse_chemistry_full', 'parse_formula',
           'fe_mg_ratio', 'GROUPS', 'expand', 'group_of']
__version__ = '1.3.0'
