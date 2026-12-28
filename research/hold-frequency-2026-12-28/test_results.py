"""Audit the historical screen and its published tables with no market archive."""
import csv
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
METRICS = ("entries", "win", "net", "dd")
WINDOWS = {"older": 700, "middle": 335, "recent": 360}


def read(filename, *fields):
    rows = {}
    with (HERE / filename).open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            key = tuple(row[k] for k in fields)
            if key in rows:
                raise ValueError(f"Duplicate {key} in {filename}")
            rows[key] = row
    return rows


def improves(row, hold):
    return all(float(row[k]) - float(hold[k]) > 1e-6 for k in METRICS)


class ResearchReport(unittest.TestCase):
    def setUp(self):
        self.results = read("results.csv", "rule")
        self.tested = read("tested.csv", "rule", "window", "case")

    def test_complete_screen(self):
        screen = read("screen.csv", "rule", "window")
        names = {key[0] for key in screen} - {"hold", "vote"}
        self.assertEqual(len(names), 119)
        keep = {n for n in names if all(
            improves(screen[n, w], screen["hold", w]) for w in WINDOWS
        )}
        self.assertEqual(len(keep), 33)
        self.assertEqual(keep | {"hold", "vote"}, {key[0] for key in self.results})
        self.assertEqual(len(self.tested), 35 * 3 * 6)
        for (name, w, case), row in self.tested.items():
            if case == "base":
                for key in METRICS:
                    self.assertAlmostEqual(float(row[key]), float(screen[name, w][key]), 6)

    def test_aggregates(self):
        monthly = read("all-months.csv", "month")
        self.assertEqual(len(monthly), 43)
        cases = ["base", "late", "fee", "joint", "impact"]
        for (name,), result in self.results.items():
            cells = [self.tested[name, w, "base"] for w in WINDOWS]
            for field in ("entries", "won", "closed"):
                self.assertEqual(sum(int(row[field]) for row in cells), int(result[field]))
            pooled = 100 * int(result["won"]) / int(result["closed"])
            self.assertAlmostEqual(pooled, float(result["win"]), 6)
            frequency = int(result["entries"]) / sum(WINDOWS.values())
            self.assertAlmostEqual(frequency, float(result["freq"]), 6)
            self.assertAlmostEqual(min(float(r["dd"]) for r in cells), float(result["dd"]), 6)
            self.assertEqual(sum(float(m[name]) < 0 for m in monthly.values()), int(result["losses"]))
            for key, group in [("pass4", cases), ("pass_rebuild", ["rebuilt"])]:
                total = sum(improves(self.tested[name, w, c], self.tested["hold", w, c])
                            for c in group for w in WINDOWS)
                self.assertEqual(total, int(result[key]))

    def test_checks_after_selection(self):
        later = read("paper-later.csv", "rule")
        paper = read("paper-history.csv", "rule", "window")
        isolated = read("isolated.csv", "rule", "window")
        self.assertEqual(set(later), set(self.results))
        for key, row in later.items():
            result = self.results[key]
            self.assertEqual(improves(row, later["hold",]), result["dec_pass"] == "True")
            if result["paper_wins"]:
                wins = sum(improves(paper[key[0], w], paper["hold", w]) for w in WINDOWS)
                self.assertEqual(wins, float(result["paper_wins"]))
            if key[0] not in ("hold", "vote"):
                worst = min(float(isolated[key[0], w]["net"]) for w in WINDOWS)
                self.assertAlmostEqual(worst, float(result["isolated_min"]), 6)


if __name__ == "__main__":
    unittest.main()
