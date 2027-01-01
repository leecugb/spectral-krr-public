"""Backward-compatible shim around the :mod:`usgs_splib` package.

Keeps the historical ``Spectral`` API used by three_panel_figure.py,
nature_tscher.py, nature_three_panel.py and run_analysis.py working unchanged.
New code should import ``usgs_splib`` directly.

Differences from the pre-2026 implementation:
- no in-place rewriting of HTMLmetadata files (decode fallback instead)
- metadata parses are cached in HTMLmetadata/.meta_cache.json
- get_feature_center no longer depends on a module-level global instance
"""
from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from usgs_splib import USGSLibrary
from usgs_splib.features import butter_lowpass

import os
root = os.environ.get('USGS_SPLIB', 'D:/usgs_splib07/')


class Spectral:
    """Legacy facade over :class:`usgs_splib.USGSLibrary`."""

    def __init__(self, splibpath):
        self.splibpath = splibpath
        self._lib = USGSLibrary(splibpath)
        self.sensor = {
            'bandpass': {k: str(v) for k, v in self._lib.sensor_bandpass.items()},
            'wavelengths': {k: str(v) for k, v in self._lib.sensor_wavelengths.items()},
        }
        self.splib = self._lib.to_dataframe()
        self._minerals: pd.DataFrame | None = None

    # ------------------------------------------------------------------ search
    def _minerals_frame(self) -> pd.DataFrame:
        if self._minerals is None:
            recs = [r for r in self._lib.records if r.category == 'Minerals']
            df = self._lib.to_dataframe(recs)
            entries = [self._lib.metadata.entry(r.meta_filename) for r in recs]
            self._lib.metadata.save()
            df.insert(1, 'mineral_type', [e.get('MINERAL_TYPE', '') for e in entries])
            df.insert(2, 'group', [e.get('group', '') for e in entries])
            df.insert(3, 'mineral', [e.get('MINERAL', '') for e in entries])
            df.insert(4, 'formula', [e.get('FORMULA', '') for e in entries])
            self._minerals = df
        return self._minerals

    def search_minerals(self, keyword) -> pd.DataFrame:
        minerals = self._minerals_frame()
        kw = keyword.lower()
        mask = (minerals['mineral_type'].str.lower().str.contains(kw, na=False)
                | minerals['group'].str.lower().str.contains(kw, na=False)
                | minerals['mineral'].str.lower().str.contains(kw, na=False)
                | minerals['name'].str.lower().str.contains(kw, na=False))
        return minerals.loc[mask].copy()

    # --------------------------------------------------------------- metadata
    def get_meta(self, names) -> pd.DataFrame:
        cols = ['SAMPLE_ID', 'MINERAL', 'COLLECTION_LOCALITY', 'ORIGINAL_DONOR',
                'CURRENT_SAMPLE_LOCATION']
        rows = []
        md = self._lib.metadata
        for name in names:
            html = md.find_by_name(name)
            entry = md.entry(html) if html else {}
            rows.append({c: entry.get(c, '') for c in cols})
        return pd.DataFrame(rows, columns=cols)

    def get_composition(self, name, material):
        md = self._lib.metadata
        html = md.find_by_name(name)
        if html is None:
            return 'invalid sample name'
        val = md.composition(html, material)
        return float(val) if val is not None else np.nan

    def get_ao(self, name):
        md = self._lib.metadata
        html = md.find_by_name(name)
        if html is None:
            return 'invalid sample name'
        val = md.a0(html)
        return float(val) if val is not None else np.nan

    # ------------------------------------------------------------ spectrum IO
    def _read_xy(self, sensor, location):
        key = 'ASD' if 'ASD' in sensor else sensor
        return self._lib.wavelengths(key), self._lib.reflectance(Path(location))

    # --------------------------------------------------------------- plotting
    def plot(self, name, sensor=None, range=None):
        if not range:
            range = (-np.inf, np.inf)
        temp = self.splib[self.splib['name'] == name]
        if sensor:
            temp = temp[temp['sensor'] == sensor]
        if len(temp) == 0:
            print('no invalid sample name' if not sensor else 'no invalid spectral found')
            return None
        plt.figure(figsize=(20, 5))
        for _, row in temp.iterrows():
            x, y = self._read_xy(row.sensor, row.location)
            mask = (y > 0) & (x > range[0]) & (x < range[1])
            plt.plot(x[mask], y[mask])
        return temp

    def plots(self, temp, k=1, range=None):
        if not range:
            range = (-np.inf, np.inf)
        plt.figure(figsize=(20, 8), dpi=100)
        kk = 0
        import re as _re
        for _, row in temp.iterrows():
            x, y = self._read_xy(row.sensor, row.location)
            mask = (y > 0) & (x > range[0]) & (x < range[1])
            xx, yy = x[mask], y[mask]
            yy = (yy - yy.min()) / (yy.max() - yy.min()) / k
            plt.plot(xx, kk / 3 + yy)
            kk += 1
            m = _re.match(r'.*?_(.*?)(_|\.)?', row['name'])
            plt.text(8, kk / 3 - 0.25, m.group(1) if m else row['name'])
        plt.savefig('usgs.png')

    def plots_(self, temp, range=None):
        if not range:
            range = (-np.inf, np.inf)
        for _, row in temp.iterrows():
            x, y = self._read_xy(row.sensor, row.location)
            mask = (y > 0) & (x > range[0]) & (x < range[1])
            plt.figure(figsize=(20, 5))
            plt.plot(x[mask], y[mask])
            print(mask.sum())

    def plots1(self, sets, range=(2.5, 25), figsize=(15, 40), file='test.png'):
        plt.figure(figsize=figsize, dpi=300)
        k = 0
        drop = []
        for i, row in sets.iterrows():
            x, y = self._read_xy(row.sensor, row.location)
            mask = (y > 0) & (x > range[0]) & (x < range[1])
            if not mask.any():
                drop.append(i)
                continue
            xx, yy = x[mask], y[mask]
            yy = (yy - yy.min()) / (yy.max() - yy.min())
            plt.plot(xx, yy + k / 3)
            plt.text(xx.min(), yy[xx.argmin()] + k / 3, row['name'])
            k += 1
        sets = sets.drop(drop, axis=0)
        q = np.arange(range[0], range[1], 0.2)
        plt.xticks(q, ['$' + '%.2f' % i + '$' for i in q])
        plt.savefig(file)
        return sets

    # --------------------------------------------------------------- analysis
    def get_feature_center(self, spectral, range):
        from scipy import signal
        x, y = self._read_xy(spectral.sensor, spectral.location)
        mask = (y > 0) & (x > range[0]) & (x < range[1])
        if not mask.any():
            return np.nan
        xx, yy = x[mask], y[mask]

        plt.figure(figsize=(20, 5))
        plt.scatter(xx, yy)

        y1 = butter_lowpass(yy)
        x2 = xx[4:-4]
        fil = np.hstack([np.ones(2), -1 * np.ones(5), np.ones(2)])
        y2 = signal.convolve(y1, fil, 'valid')
        cx = x2[y2.argmax()]
        tx = xx[(cx - 0.1 < xx) & (xx < cx + 0.1)]
        ty = yy[(cx - 0.1 < xx) & (xx < cx + 0.1)]
        plt.scatter(tx[ty.argmin()], ty.min(), marker='o', c='r')
        plt.xlabel(spectral['name'])
        return tx[ty.argmin()]


if __name__ == '__main__':
    a = Spectral(root)
    print("成功初始化 Spectral 对象")
    print(f"共加载 {len(a.splib)} 条光谱记录")
    print("前5条记录:")
    print(a.splib.head())
