"""Run with the frozen studies as the first argument, from anywhere."""
import copy
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from serve import HERE, annual_assets, archive_data, verify_marks

ROOT = Path(os.environ["STUDIES"]).resolve() if os.environ.get("STUDIES") else None


class AnnualComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if ROOT is None:
            raise unittest.SkipTest("Set STUDIES to the offline research directory")
        home = Path.cwd()
        cls.addClassCleanup(os.chdir, home)
        original, cls.cv = archive_data(ROOT)
        cls.work = ROOT / "swing-launch-concentration"
        cls.catalog = json.loads((cls.work / "combined.json").read_text())
        cls.marks = json.loads((HERE / "marks.json").read_text())
        cls.html, cls.js = annual_assets(cls.work)
        cls.cv_html = original.archive

    def test_catalog_binding(self):
        verify_marks(self.work, self.catalog, self.marks)
        for field in ["catalog", "cases", "marks"]:
            invalid = copy.deepcopy(self.marks)
            invalid[field] = {}
            with self.assertRaises(ValueError):
                verify_marks(self.work, self.catalog, invalid)

    def test_both_views(self):
        self.assertEqual(len(self.cv), 12)
        self.assertIn(b"selectStrat(rule, year)", self.cv_html)
        self.assertIn(b'id="tblSum"', self.html)
        self.assertIn(b'id="plot"', self.html)
        self.assertIn(b'id="ledger"', self.html)
        subprocess.run(["node", "--check"], input=self.js, check=True)

    def test_boundary_matches_original_hourly_charts(self):
        # 2024-01-01 09:00 KST, independently read from /play/{id}/{case}/0/1.
        for index, case, expected in [(0, 0, 5118.496355), (147, 0, 5574.121577),
                                      (170, 0, 4549.031797), (245, 0, 4327.256476),
                                      (245, 5, 4225.380852)]:
            rule = self.catalog["items"][index]["rule"]
            self.assertAlmostEqual(self.marks["marks"][rule][case], expected, delta=1e-6)

    def test_each_scenario_and_year(self):
        # Run the same pure scoring functions used to render the table.
        payload = dict(self.catalog, firstYearEquity=self.marks["marks"], cv=self.cv)
        core = self.js.split(b"const cs=$('plot')")[0]
        self.assertLess(len(core), len(self.js))
        program = core + (HERE / "test_yearly.js").read_bytes()
        subprocess.run(["node", "-e", program.decode()], input=json.dumps(payload).encode(), check=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        ROOT = Path(sys.argv.pop(1)).resolve()
    unittest.main()
