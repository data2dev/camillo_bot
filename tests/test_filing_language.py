import csv
import gzip
import json
import random
import tempfile
import unittest
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from backtest import filing_language as study
from signals import filing_text

SETTINGS = {"holdout_end": date(2023, 12, 31), "extreme_share": 0.1, "words_per_side": 5,
            "min_extreme_companies": 2}


class FilingTextTest(unittest.TestCase):
    def test_html_to_text_drops_hidden_xbrl_and_tags(self):
        raw = ("<html><ix:header><ix:hidden>secret facts</ix:hidden></ix:header>"
               "<div style='display:none'>hidden</div><p>Strong&nbsp;demand &amp; backlog.</p></html>")
        self.assertEqual(filing_text.html_to_text(raw), "Strong demand & backlog.")

    def test_phrase_groups(self):
        text = ("We saw record demand and a growing backlog. Headwinds and softness persisted. "
                "We are raising our full-year guidance. Uncertainty may remain. Generative AI helps.")
        values = filing_text.features(text)
        self.assertGreater(values["demand_strength"], 0)
        self.assertGreater(values["headwinds"], 0)
        self.assertGreater(values["guidance_up"], 0)
        self.assertEqual(values["guidance_down"], 0)
        self.assertGreater(values["ai"], 0)
        self.assertEqual(values["words"], len(filing_text.tokens(text)))

    def test_guidance_down_and_distress(self):
        values = filing_text.features("We lowered our outlook. There is substantial doubt about going concern.")
        self.assertGreater(values["guidance_down"], 0)
        self.assertGreater(values["distress"], 0)

    def test_term_counts_and_cosine(self):
        words = filing_text.tokens("cloud revenue grew and cloud revenue grew again")
        counts = filing_text.term_counts(words)
        self.assertEqual(counts["cloud"], 2)
        self.assertEqual(counts["cloud revenue"], 2)
        self.assertNotIn("and", counts)
        self.assertAlmostEqual(filing_text.cosine(counts, counts), 1.0)
        self.assertEqual(filing_text.cosine(counts, Counter({"other": 1})), 0.0)


class WindowTest(unittest.TestCase):
    sessions = [date(2024, 1, day) for day in (2, 3, 4, 5, 8, 9)]

    def test_reaction_window_spans_release_day(self):
        self.assertEqual(study.reaction_window(self.sessions, date(2024, 1, 4)), (date(2024, 1, 3), date(2024, 1, 5)))
        self.assertEqual(study.reaction_window(self.sessions, date(2024, 1, 6)), (date(2024, 1, 5), date(2024, 1, 8)))
        self.assertIsNone(study.reaction_window(self.sessions, date(2024, 1, 2)))

    def test_drift_starts_after_filing(self):
        self.assertEqual(study.drift_window(self.sessions, date(2024, 1, 3), 2), (date(2024, 1, 4), date(2024, 1, 8)))
        self.assertIsNone(study.drift_window(self.sessions, date(2024, 1, 8), 2))

    def test_report_must_be_filed_before_release(self):
        reports = [(date(2024, 1, 1), "a"), (date(2024, 4, 1), "b")]
        self.assertEqual(study.latest_report_before(reports, date(2024, 4, 1), 150), "a")
        self.assertEqual(study.latest_report_before(reports, date(2024, 4, 2), 150), "b")
        self.assertIsNone(study.latest_report_before(reports, date(2024, 12, 1), 150))

    def test_pick_exhibit(self):
        names = ["a10q.htm", "ex99-2.htm", "ex99-1.htm", "R1.htm"]
        self.assertEqual(study.pick_exhibit(names), "ex99-1.htm")
        self.assertEqual(study.pick_exhibit(["d123dex991.htm"]), "d123dex991.htm")
        self.assertIsNone(study.pick_exhibit(["form8k.htm"]))


class StatisticsTest(unittest.TestCase):
    def test_ranks_average_ties(self):
        self.assertEqual(list(study.ranks([10, 20, 20, 5])), [2.0, 3.5, 3.5, 1.0])

    def test_spearman_and_mann_whitney(self):
        self.assertAlmostEqual(study.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertGreater(study.mann_whitney_z([5, 6, 7], [1, 2, 3]), 1.5)

    def test_benjamini_hochberg(self):
        self.assertEqual(study.benjamini_hochberg([0.01, 0.04, 0.03]), [0.03, 0.04, 0.04])


def write_synthetic_study(folder: Path):
    """Companies whose reports say 'backlog' beat SPY in the next reaction; 'impairment' ones lag."""
    rng = random.Random(7)
    docs, events, terms = [], [], []
    for cik in range(1, 41):
        for quarter in range(24):
            filed = date(2020, 2, 1) + timedelta(days=91 * quarter)
            release = filed + timedelta(days=60)
            accession = f"{cik}-{quarter}"
            good = rng.random() < 0.5
            word = "backlog" if good else "impairment"
            values = {name: rng.random() for name in study.FEATURES}
            values["demand_strength"] = (2 if good else 0) + rng.random()
            docs.append({"accession": accession, "kind": "report", "cik": cik, "ticker": f"T{cik}",
                         "form": "10-Q", "filed": filed, **values, "similarity_yoy": rng.random(),
                         "drift_excess": rng.gauss(0, 0.05)})
            terms.append({"id": accession, "kind": "report", "cik": cik,
                          "terms": {word: 3, "revenue": 5, f"noise{rng.randrange(30)}": 1}})
            events.append({"cik": cik, "ticker": f"T{cik}", "sic": "", "release": release,
                           "excess": (0.04 if good else -0.04) + rng.gauss(0, 0.01),
                           "report_accession": accession, "release_accession": ""})
    for name, rows in (("documents.csv", docs), ("events.csv", events)):
        with (folder / name).open("w", newline="") as file:
            fields = sorted({key for row in rows for key in row})
            writer = csv.DictWriter(file, fields)
            writer.writeheader()
            writer.writerows(rows)
    with gzip.open(folder / "terms.jsonl.gz", "wt", encoding="utf-8") as file:
        for record in terms:
            file.write(json.dumps(record) + "\n")


class AnalyzeTest(unittest.TestCase):
    def test_finds_planted_signal_in_both_periods(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            write_synthetic_study(folder)
            report = study.analyze(folder, SETTINGS)
            self.assertIn("| demand_strength |", report)
            line = next(row for row in report.splitlines() if row.startswith("| demand_strength |"))
            self.assertIn("holds in both", line)
            self.assertIn("`backlog`", report)
            with (folder / "word_results.csv").open() as file:
                words = list(csv.DictReader(file))
            winners = {row["term"] for row in words if row["side"] == "winner"}
            losers = {row["term"] for row in words if row["side"] == "loser"}
            self.assertIn("backlog", winners)
            self.assertIn("impairment", losers)

    def test_filter_terms_keeps_widely_used_terms(self):
        with tempfile.TemporaryDirectory() as directory:
            source, target = Path(directory, "raw.jsonl.gz"), Path(directory, "kept.jsonl.gz")
            with gzip.open(source, "wt", encoding="utf-8") as file:
                for cik in range(3):
                    file.write(json.dumps({"id": str(cik), "kind": "report", "cik": cik,
                                           "terms": {"common": 1, f"rare{cik}": 1}}) + "\n")
            study.filter_terms(source, target, 3)
            with gzip.open(target, "rt", encoding="utf-8") as file:
                kept = [json.loads(line)["terms"] for line in file]
            self.assertEqual(kept, [{"common": 1}] * 3)


if __name__ == "__main__":
    unittest.main()
