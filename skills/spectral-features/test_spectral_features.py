# -*- coding: utf-8 -*-
"""Run the self-contained spectral feature regression tests with python
test_spectral_features.py."""
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import analyze as af                     # noqa: E402

DATA = ROOT / 'tests' / 'data'
# upper_hull_v1 changed the two interpolated Cobalt centers relative to the
# former endpoint-chord replay: 1.089->1.090 and 1.642->1.638 micrometres.
COBALT_MAIN = [0.483, 0.590, 0.865, 1.090, 1.638, 2.042]
PLYWOOD_DISCRETE = [1.209, 1.448, 1.921, 2.096, 2.269]
BAND_KEYS = {'center', 'raw_band_pos', 'endpoints', 'depth', 'width', 'status',
             'raw_at_endpoint', 'window_sensitive', 'narrowing',
             'modifier_candidates', 'mechanism_candidates',
             'computed_semantic', 'fingerprint'}
STATUSES = {'ok', 'shoulder_candidate', 'noise_level', 'edge_artifact_candidate',
            'geometry_unresolved', 'position_mismatch_review'}


def load_xy(path: Path):
    vals = af.numeric_values(path, first_column_only=False)
    return vals[0::2], vals[1::2]


def anchored(x, y, center):
    cx, cy = af.clean(x, y)
    sigma = af.noise_sigma(list(cy))
    median = sorted(cy)[len(cy) // 2] or 1.0
    floor = max(0.003, 3 * sigma / median)
    return af.anchored_band(list(cx), list(cy), center, floor)


class ContinuumGeometry(unittest.TestCase):
    def test_upper_hull_prevents_internal_peak_cr_above_one(self):
        x = [0.0, 1.0, 2.0]
        y = [1.0, 1.2, 1.0]
        cr = af.continuum_cr(x, y, 0, 2)
        self.assertTrue(all(value <= 1.0 + 1e-12 for value in cr))
        self.assertAlmostEqual(cr[1], 1.0)

    def test_upper_hull_preserves_v_absorption(self):
        x = [0.0, 1.0, 2.0]
        y = [1.0, 0.8, 1.0]
        cr = af.continuum_cr(x, y, 0, 2)
        self.assertAlmostEqual(cr[0], 1.0)
        self.assertAlmostEqual(cr[1], 0.8)
        self.assertAlmostEqual(cr[2], 1.0)
    def test_upper_hull_handles_degenerate_and_nonfinite_inputs(self):
        self.assertEqual(af.upper_continuum([1.0], [0.7]), [0.7])
        self.assertEqual(af.upper_continuum([], []), [])
        with self.assertRaises(ValueError):
            af.upper_continuum([0.0, 1.0], [1.0])
        values = af.upper_continuum([0.0, 1.0, float("nan"), 2.0], [1.0, 0.8, 0.9, 1.0])
        self.assertEqual(values[:2], [1.0, 1.0])
        self.assertTrue(math.isnan(values[2]))
        self.assertEqual(values[3], 1.0)
        self.assertTrue(all(math.isnan(value) for value in af.upper_continuum([float("nan")], [1.0])))

    def test_upper_hull_duplicate_and_unsorted_axes_are_deterministic(self):
        values = af.upper_continuum([2.0, 0.0, 1.0, 1.0], [1.0, 1.0, 0.8, 1.2])
        self.assertEqual(values, [1.0, 1.0, 1.2, 1.2])

    def test_lower_hull_preserves_peak_prominence_without_mechanism_claim(self):
        x = [0.0, 1.0, 2.0]
        values = af.lower_continuum(x, [1.0, 1.2, 1.0])
        self.assertEqual(values, [1.0, 1.0, 1.0])
        self.assertAlmostEqual(1.2 / values[1] - 1.0, 0.2)

    def test_lower_hull_preserves_valley_and_handles_degenerate_inputs(self):
        self.assertEqual(af.lower_continuum([0.0, 1.0, 2.0], [1.0, 0.8, 1.0]), [1.0, 0.8, 1.0])
        self.assertEqual(af.lower_continuum([1.0], [0.7]), [0.7])
        self.assertEqual(af.lower_continuum([], []), [])
        with self.assertRaises(ValueError):
            af.lower_continuum([0.0, 1.0], [1.0])

    def test_lower_hull_duplicate_and_unsorted_axes_are_deterministic(self):
        values = af.lower_continuum([2.0, 0.0, 1.0, 1.0], [1.0, 1.0, 0.8, 1.2])
        self.assertEqual(values, [1.0, 1.0, 0.8, 0.8])


class CobaltReplay(unittest.TestCase):
    """Replay card 252, Cobalt violet GDS803, ASDFRa AREF, 2151 points."""

    @classmethod
    def setUpClass(cls):
        cls.xy = load_xy(DATA / 'cobalt_violet_gds803_asdfr.txt')
        cls.r = af.analyze(*cls.xy)
        cls.mains = [b for b in cls.r['bands'] if b['type'] == 'band' and b['status'] == 'ok']

    def test_input_qa(self):
        qa = self.r['input_qa']
        self.assertEqual(qa['input_points'], 2151)
        self.assertEqual(qa['accepted_points'], 2151)
        self.assertEqual(qa['dropped'], 0)
        self.assertGreater(qa['noise_sigma'], 0)
        self.assertGreaterEqual(qa['depth_floor_3sigma'], 0.003)

    def test_six_main_bands(self):
        centers = [b['center'] for b in self.mains]
        self.assertEqual(len(centers), 6)
        for got, want in zip(centers, COBALT_MAIN):
            self.assertAlmostEqual(got, want, delta=5e-4)

    def test_main_intervals_do_not_overlap(self):
        """Check non-overlapping main intervals, excluding shoulders nested in their flanks."""
        iv = sorted((b['endpoints'] for b in self.mains))
        for (la, ra), (lb, rb) in zip(iv, iv[1:]):
            self.assertGreaterEqual(lb, ra)

    def test_peak_0385_detected(self):
        self.assertTrue(any(abs(p - 0.385) < 1e-6 for p in self.r['peak_positions']))

    def test_no_endpoint_artifacts(self):
        self.assertFalse(any(b['status'] == 'edge_artifact_candidate' for b in self.r['bands']))
        for b in self.mains:
            self.assertFalse(b['raw_at_endpoint'])

    def test_anchored_weak_shoulders(self):
        b409 = anchored(*self.xy, 0.409)
        self.assertEqual(b409['status'], 'ok')
        self.assertAlmostEqual(b409['center'], 0.409, delta=5e-4)
        self.assertAlmostEqual(b409['endpoints'][0], 0.400, delta=5e-4)
        # upper_hull_v1 moves this interpolated shoulder endpoint from 0.416
        # to 0.417 micrometres; the old endpoint-chord value is not retained.
        self.assertAlmostEqual(b409['endpoints'][1], 0.417, delta=5e-4)
        b676 = anchored(*self.xy, 0.676)
        self.assertEqual(b676['status'], 'ok')
        self.assertAlmostEqual(b676['center'], 0.675, delta=5e-4)
        self.assertAlmostEqual(b676['endpoints'][0], 0.663, delta=5e-4)
        self.assertAlmostEqual(b676['endpoints'][1], 0.689, delta=5e-4)

    def test_output_schema(self):
        for b in self.r['bands']:
            self.assertTrue(BAND_KEYS <= set(b))
            self.assertIn(b['status'], STATUSES)
            fp = b['fingerprint']
            self.assertEqual(fp['point_count'], len(fp['points']))
            self.assertAlmostEqual(fp['left'], b['endpoints'][0])
            self.assertAlmostEqual(fp['right'], b['endpoints'][1])
            if b['status'] == 'shoulder_candidate':
                self.assertLessEqual(b['depth'], 0.10)


class PlywoodReplay(unittest.TestCase):
    """Check diagnostic bands on card 364, Plywood GDS365 Fresh Pine, ASDFRa AREF."""

    @classmethod
    def setUpClass(cls):
        cls.r = af.analyze(*load_xy(DATA / 'plywood_gds365_asdfr.txt'))
        cls.centers = [b['center'] for b in cls.r['bands']]

    def test_discrete_bands_covered(self):
        for want in PLYWOOD_DISCRETE:
            nearest = min(abs(c - want) for c in self.centers)
            self.assertLessEqual(nearest, 0.002, f'诊断带 {want} 未覆盖（最近邻差 {nearest}）')

    def test_feature_region_populated(self):
        """Require a detection within 1.64–1.862 µm around the 1.748 µm feature."""
        inside = [c for c in self.centers if 1.64 <= c <= 1.862]
        self.assertTrue(inside)


class MicroclineReplay(unittest.TestCase):
    """Check the 1.4135 and 1.915 µm anchors on card 308, Microcline HS103.3B, BECKc AREF."""

    @classmethod
    def setUpClass(cls):
        cls.r = af.analyze(*load_xy(DATA / 'microcline_hs103_3b_beck.txt'))

    def test_anchor_positions(self):
        centers = [b['center'] for b in self.r['bands']]
        for want in (1.4135, 1.915):
            nearest = min(abs(c - want) for c in centers)
            self.assertLessEqual(nearest, 5e-4, f'{want} 未复现（最近邻差 {nearest}）')


class InputHygiene(unittest.TestCase):
    """Reject malformed headers and inconsistent lengths before feature detection."""

    def test_length_mismatch_raises(self):
        with self.assertRaises(ValueError):
            af.clean([0.35, 0.36, 0.37], [0.5, 0.6])

    def test_out_of_range_and_duplicates_removed(self):
        x, y = af.clean([2151.0, 0.35, 0.35, 0.36, 0.005],
                        [0.5, 0.5, 0.6, 0.55, 0.7])
        self.assertNotIn(2151.0, x)          # Physical bounds remove numeric header values from the wavelength axis.
        self.assertNotIn(0.005, x)
        self.assertEqual(len(x), len(set(x)))  # Deduplicate wavelengths.

    def test_header_tokens_skipped(self):
        vals = af.numeric_values(DATA / 'cobalt_violet_gds803_asdfr.txt')
        self.assertTrue(all(isinstance(v, float) for v in vals))
        self.assertEqual(len(vals), 2151)

    def test_negative_and_nonfinite_reflectance_explicit_qa(self):
        x = [0.8, 0.85, 0.9, 0.95, 1.0, 1.05, 1.1]
        y = [0.5, -0.02, 0.4, float('nan'), 0.45, float('inf'), -0.1]
        cx, cy, qa = af.clean_with_qa(x, y)
        self.assertEqual(qa['negative_reflectance_count'], 2)
        self.assertEqual(qa['nonfinite_reflectance_count'], 2)
        self.assertIn('negative_reflectance_nonphysical', qa['warnings'])
        self.assertIn('nonfinite_or_extreme_reflectance_dropped', qa['warnings'])
        self.assertEqual(qa['physical_input_state'], 'nonphysical_negative_reflectance_flagged')
        # Legacy-compatible default retains negative points for traceability, flagged in QA.
        self.assertEqual(len(cx), 5)
        self.assertIn(-0.02, cy)

        # Explicit allow_negative=False drops them and reports the dropped count.
        dx, dy, dqa = af.clean_with_qa(x, y, allow_negative=False)
        self.assertEqual(dqa['dropped_negative_reflectance_count'], 2)
        self.assertTrue(all(v > 0 for v in dy))
        self.assertEqual(dx, [0.8, 0.9, 1.0])
        self.assertEqual(af.clean(x, y, allow_negative=False), (dx, dy))

        # Nonfinite wavelength and out-of-domain wavelength counts are separate.
        _, _, wqa = af.clean_with_qa([float('nan'), 0.005, 2000.0, 1.0], [0.5, 0.5, 0.5, 0.6])
        self.assertEqual(wqa['nonfinite_wavelength_count'], 1)
        self.assertEqual(wqa['out_of_range_wavelength_count'], 2)

    def test_nonpositive_continuum_never_yields_cr_depth(self):
        x = [0.9, 1.0, 1.1, 1.2, 1.3]
        y = [0.0, -0.2, -0.1, -0.2, 0.0]  # endpoints are upper-hull maxima at zero
        crs = af.continuum_cr(x, y, 0, len(x) - 1)
        self.assertTrue(all(math.isnan(c) for c in crs))
        geom = af.band_geometry(x, y, 0, len(x) - 1)
        self.assertTrue(geom['nonpositive_continuum'])
        self.assertTrue(math.isfinite(geom['depth']))

        # Anchored geometry on an all-negative/zero window is unresolved, never ok.
        gx = [1.0 + 0.001 * i for i in range(41)]
        gy = [-0.01] * 41
        band = af.anchored_band(gx, gy, 1.02, 0.003)
        self.assertEqual(band['status'], 'geometry_unresolved_nonpositive_continuum')
        self.assertEqual(band['geometry_status_before_noise'], 'geometry_unresolved_nonpositive_continuum')
        self.assertFalse(band['position_compatible'])
        self.assertTrue(math.isfinite(band['depth']))

        report = af.analyze(gx, gy)
        self.assertTrue(all(b['status'] != 'ok' for b in report['bands']))
        self.assertEqual(report['input_qa']['negative_reflectance_count'], 41)

    def test_analyze_all_invalid_points_returns_empty_report(self):
        report = af.analyze([2151.0, 2152.0], [float('nan'), 0.5])
        self.assertEqual(report['points'], 0)
        self.assertIsNone(report['coverage'])
        self.assertEqual(report['bands'], [])
        self.assertEqual(report['input_qa']['physical_input_state'], 'empty_after_cleaning')

    def test_replay_spectra_input_qa_states_are_explicit(self):
        # ASD spectra have strictly positive reflectance; BECKc microcline has
        # real negative dark-subtracted points, which are flagged (not silently ignored).
        for name in ('cobalt_violet_gds803_asdfr.txt', 'plywood_gds365_asdfr.txt'):
            report = af.analyze(*load_xy(DATA / name))
            qa = report['input_qa']
            self.assertEqual(qa['negative_reflectance_count'], 0, name)
            self.assertEqual(qa['physical_input_state'], 'ok', name)
        beck_report = af.analyze(*load_xy(DATA / 'microcline_hs103_3b_beck.txt'))
        beck_qa = beck_report['input_qa']
        self.assertGreater(beck_qa['negative_reflectance_count'], 0)
        self.assertIn('negative_reflectance_nonphysical', beck_qa['warnings'])
        self.assertEqual(beck_qa['physical_input_state'], 'nonphysical_negative_reflectance_flagged')
        self.assertTrue(all(math.isfinite(b['depth']) for b in beck_report['bands']))


if __name__ == '__main__':
    unittest.main(verbosity=2)
