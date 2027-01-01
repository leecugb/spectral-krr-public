"""Regression and negative controls. No project services or external data needed."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parent))
import audit


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results, cls.decisions = audit.audit()
        cls.features = audit.rows("features.csv")
        cls.members = audit.rows("members.csv")

    def test_observations(self):
        p = self.results["peaks"]
        self.assertEqual([p["previous_mismatch"],p["endpoint_mismatch"],p["status"]["ok"]], [22,0,27])
        self.assertEqual(sum(p["status"].values()),34)
        self.assertEqual(self.results["eligible"], [772,269])

    def test_scale(self):
        self.assertEqual(self.results["levels"], {1:192, 2:59, 3:259})
        self.assertEqual(self.results["coverage_0_1_2plus"][3], {0:11,1:86,2:162})
        self.assertEqual(len(self.decisions),510)
        self.assertEqual(self.results["strict"], {1:196,2:55,3:259})

    def test_coverage_definitions(self):
        tests = self.results["l3_sensitivity"]
        self.assertEqual([tests[k][2] for k in ("explicit","qualified","full_support")], [149,158,66])
        self.assertEqual(sum(self.results["unresolved_links"].values()),385)

    def test_sensitivity(self):
        for label, counts in zip(("alternatives","unassigned","split","joint"),
                                 [(7,0,42),(1,2,2),(0,2,2),(8,4,46)]):
            c = self.results["changes"][label]
            self.assertEqual((c["raised"],c["all_units"],c["eligible"]),counts)

    def test_wrong_source_same_record(self):
        with self.assertRaisesRegex(ValueError, "Source mismatch"):
            audit.validate_links(self.features,[dict(self.members[0],source="attribution:wrong")]+self.members[1:])

    def test_wrong_record(self):
        with self.assertRaisesRegex(ValueError, "Source mismatch"):
            audit.validate_links(self.features,[dict(self.members[0],record="wrong")]+self.members[1:])

    def test_omission_and_duplicate(self):
        for rows in [self.members[1:],self.members+self.members[:1]]:
            with self.assertRaisesRegex(ValueError, "Source mismatch"):
                audit.validate_links(self.features,rows)

    def test_tied_records_do_not_pool(self):
        key = ("sample","model:test")
        features = {}
        links = []
        for idx in range(4):
            u = str(idx)
            features["sample",u] = dict(unresolved=str(idx%2))
            links.append(dict(entry="sample",source=key[1],record=str(idx//2),uid=u,unit=u,
                              eligible="1",region="one",conflict="0",joint="0",competing="0",level="3"))
        tab,_,_ = audit.tabulate(links,features)
        self.assertEqual(tab[key]["covered"],1)


if __name__=="__main__":
    unittest.main()
