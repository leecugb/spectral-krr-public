"""Modern USGS Spectral Library v7 reader.

Quick start::

    from usgs_splib import USGSLibrary

    lib = USGSLibrary('D:/usgs_splib07')
    recs = lib.search('muscovite', sensor=['BECK', 'NIC4'],
                      exclude=['+', 'low-Al', 'med'])
    spec = lib.load(recs[0])
    feat = spec.absorption_feature()          # center/discrete/correction/sampling
    wl_nm = feat.center * 1000
    al2o3 = lib.metadata.composition(recs[0].meta_filename, 'Al2O3')
    center, dep2200 = spec.absorption_depth()  # continuum-removed depth
"""
from .core import USGSLibrary
from .features import (AbsorptionFeature, absorption_center, absorption_depth,
                       absorption_feature, butter_lowpass, continuum_removal)
from .metadata import MetadataStore, mineral_group
from .models import Record, Spectrum

__all__ = [
    'USGSLibrary', 'Record', 'Spectrum', 'MetadataStore',
    'AbsorptionFeature', 'absorption_center', 'absorption_depth',
    'absorption_feature', 'butter_lowpass', 'continuum_removal', 'mineral_group',
]
__version__ = '1.3.0'
