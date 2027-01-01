"""Specimen chemistry parsing for RELAB.

Chemistry lives in ``data_ancillary_chemistry/<specimen_id>_specimenchemistry.csv``
(one row per analysed phase; a specimen can have several rows, e.g. a rock
with separate mineral separates). Only a minority of specimens have chemistry
(~900 of many thousand) — ``None`` is a normal result, not an error.
"""
from __future__ import annotations

import csv
import io

# Oxide columns end in '_percent'; trace elements in '_ppm' are kept separately.
# v1.2: Loss_On_Ignition has no '_percent' suffix and was silently dropped
# (all 946 rows, audit 2026-08-17) — rescued as oxides['LOI']; the
# Sources_And_Methods metadata column is now carried as row['sources_methods'].
def parse_chemistry_csv(text: str) -> list[dict]:
    """Parse one specimenchemistry CSV → list of phase rows.

    Each row: {'phase': str, 'phase_abbreviation': str,
               'oxides': {oxide: wt%}, 'traces_ppm': {el: ppm},
               'sources_methods': str, 'notes': str}
    """
    rows = []
    reader = csv.DictReader(io.StringIO(text))
    for raw in reader:
        oxides, traces = {}, {}
        for k, v in raw.items():
            if v is None:
                continue
            v = v.strip()
            if not v:
                continue
            if k.endswith('_percent'):
                name = k[:-8]
                name = 'FeO' if name == 'x_FeO' else name  # RELAB quirk
                try:
                    oxides[name] = float(v)
                except ValueError:
                    continue
            elif k == 'Loss_On_Ignition':
                try:
                    oxides['LOI'] = float(v)
                except ValueError:
                    continue
            elif k.endswith('_ppm'):
                try:
                    traces[k[:-4]] = float(v)
                except ValueError:
                    continue
        rows.append({
            'phase': (raw.get('Phase') or '').strip(),
            'phase_abbreviation': (raw.get('Phase_Abbreviation') or '').strip(),
            'oxides': oxides,
            'traces_ppm': traces,
            'sources_methods': (raw.get('Sources_And_Methods') or '').strip(),
            'notes': (raw.get('Additional_Notes') or '').strip(),
        })
    return rows
