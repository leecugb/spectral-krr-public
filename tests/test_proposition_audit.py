import copy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import proposition_audit as audit


class PropositionAuditTests(unittest.TestCase):
    def test_content_hash_ignores_version_control_only(self):
        value = {"samples": [{"entry": "x"}], "version_control": {"revision": 1}}
        before = audit.content_sha256(value)
        changed = copy.deepcopy(value)
        changed["version_control"]["revision"] = 2
        self.assertEqual(before, audit.content_sha256(changed))
        changed["samples"][0]["entry"] = "y"
        self.assertNotEqual(before, audit.content_sha256(changed))

    def test_numeric_range_patterns(self):
        positives = [
            "between 2.2 and 2.3 microns",
            "from 1.4 to 1.6 µm",
            "in the 2 - 2.5 micron region",
            "electronic region (0.35- 1.35 microns)",
            "between 1 and 2 microns",
        ]
        for text in positives:
            with self.subTest(text=text):
                self.assertTrue(audit.NUMERIC_RANGE.search(text))

    def test_non_range_to_and_lists_are_not_numeric_ranges(self):
        negatives = [
            "probably due to the presence of a 2.2 micron band",
            "bands at 2.3504 and 2.4581 microns",
            "an absorption attributable to moss at 0.68 micron",
            "the 1.40/1.42 micron band depth ratio",
        ]
        for text in negatives:
            with self.subTest(text=text):
                self.assertFalse(audit.NUMERIC_RANGE.search(text))

    def test_feature_projection_preserves_identity_and_semantics(self):
        feature = {
            "uid": "F001", "wavelength": 1.4, "feature_type": "band",
            "sentence_ids": ["S01"], "semantic": "expert",
            "computed_semantic": "computed", "vector": {"points": [1, 2]},
        }
        projected = audit.feature_projection(feature)
        self.assertEqual(projected["uid"], "F001")
        self.assertEqual(projected["sentence_ids"], ["S01"])
        self.assertEqual(projected["semantic"], "expert")
        self.assertNotIn("vector", projected)


if __name__ == "__main__":
    unittest.main()
