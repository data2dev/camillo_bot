"""Lazy Prices, fixed: do companies that rewrite their risk factors and MD&A underperform?

Cohen, Malloy and Nguyen (2020) found that firms whose 10-K/10-Q text changes a lot from the
same report a year earlier tend to underperform over the following months. The first pass in
``filing_language`` compared whole filings with stopwords left in, which put almost every
similarity at 0.995. This pass compares only Item 1A (Risk Factors) and MD&A, without stopwords,
against the same form filed 300-430 days earlier.

Pre-registered before running: the main measure is cosine similarity of the combined risk-factor
and MD&A word counts. The expected sign is positive (more similar = better). The "changers" are the
least similar fifth of filings within each calendar quarter. Outcome: 63-session move vs SPY from
the session after filing (from the saved filing-language run). Discovery 2024-26, holdout 2020-23.
"""

import argparse
import csv
import logging
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from math import log, sqrt
from pathlib import Path
from statistics import mean

from backtest import filing_controls, filing_language as study
from signals.filing_text import STOPWORDS, cosine, html_to_text, tokens
from utils.config import load_section

LOG = logging.getLogger(__name__)
SEP = r"[\s.:\-–—]*"
ITEM = r"item\s*"
APOSTROPHE = r".{0,3}s"
SECTIONS = {
    "10-K": {
        "risk": (rf"{ITEM}1a{SEP}risk\s+factors",
                 rf"{ITEM}1b{SEP}|{ITEM}1c{SEP}cybersecurity|{ITEM}2{SEP}(description\s+of\s+)?propert"),
        "mdna": (rf"{ITEM}7{SEP}management{APOSTROPHE}\s+discussion",
                 rf"{ITEM}7a{SEP}|{ITEM}8{SEP}(consolidated\s+)?financial\s+statements"),
    },
    "10-Q": {
        "risk": (rf"{ITEM}1a{SEP}risk\s+factors",
                 rf"{ITEM}2{SEP}unregistered|{ITEM}3{SEP}defaults|{ITEM}4{SEP}mine|{ITEM}5{SEP}other\s+information"
                 rf"|{ITEM}6{SEP}exhibits"),
        "mdna": (rf"{ITEM}2{SEP}management{APOSTROPHE}\s+discussion",
                 rf"{ITEM}3{SEP}quantitative|{ITEM}4{SEP}controls"),
    },
}
COMPILED = {form: {name: (re.compile(start, re.I), re.compile(end, re.I)) for name, (start, end) in parts.items()}
            for form, parts in SECTIONS.items()}
MEASURES = ["combined_similarity", "mdna_similarity", "risk_similarity", "combined_jaccard", "length_change"]


def extract_section(text: str, form: str, name: str) -> str:
    """The longest span from a section heading to the next closing heading.
    Taking the longest skips the table of contents, where headings sit next to each other."""
    start_pattern, end_pattern = COMPILED[form][name]
    best = ""
    for start in start_pattern.finditer(text):
        end = end_pattern.search(text, start.end())
        if end and end.start() - start.end() > len(best):
            best = text[start.end():end.start()]
    return best


def content_counts(text: str) -> Counter:
    return Counter(word for word in tokens(text) if word not in STOPWORDS and len(word) > 2)


def jaccard(first: Counter, second: Counter) -> float:
    a, b = set(first), set(second)
    return len(a & b) / len(a | b) if a | b else 0.0


def prior_match(history, filed: date, form: str):
    for earlier, earlier_form, sections in reversed(history):
        if earlier_form == form and 300 <= (filed - earlier).days <= 430:
            return sections
    return None


def compare(current: dict, earlier: dict) -> dict:
    result = {}
    for name in ("risk", "mdna"):
        if current[name] and earlier[name]:
            result[f"{name}_similarity"] = cosine(current[name], earlier[name])
    combined_now = current["risk"] + current["mdna"]
    combined_then = earlier["risk"] + earlier["mdna"]
    if current["mdna"] and earlier["mdna"]:
        result["combined_similarity"] = cosine(combined_now, combined_then)
        result["combined_jaccard"] = jaccard(combined_now, combined_then)
        size_now, size_then = sum(combined_now.values()), sum(combined_then.values())
        result["length_change"] = abs(log(size_now / size_then)) if size_now and size_then else None
    return result


# ---------------------------------------------------------------- collection


def collect(study_dir: Path, out: Path, settings):
    contact = os.environ.get("SEC_CONTACT_EMAIL", "").strip()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", contact):
        raise ValueError("Set SEC_CONTACT_EMAIL to a real contact email for live EDGAR requests")
    sec = study.Sec(f"Camillo Bot Research {contact}", settings["request_interval"])
    with (study_dir / "universe.csv").open(newline="") as file:
        universe = list(csv.DictReader(file))
    out.mkdir(parents=True, exist_ok=True)
    fields = ["accession", "cik", "ticker", "form", "filed", "risk_words", "mdna_words", *MEASURES]
    with (out / "sections.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, fields)
        writer.writeheader()
        for number, company in enumerate(universe, 1):
            cik = int(company["cik"])
            LOG.info("[%s/%s] %s (%s requests so far)", number, len(universe), company["ticker"], sec.requests)
            try:
                _, rows = study.filing_rows(sec, cik, settings["docs_start"], settings["as_of"])
            except Exception as error:
                LOG.warning("No filings for %s: %s", company["ticker"], error)
                continue
            history = []
            for filed, form, _, accession, document in rows:
                if form not in SECTIONS or not document:
                    continue
                try:
                    text = html_to_text(sec.get_text(study.document_url(cik, accession, document)))
                except Exception as error:
                    LOG.warning("Skipping %s %s: %s", company["ticker"], accession, error)
                    continue
                sections = {name: content_counts(extract_section(text, form, name)) for name in ("risk", "mdna")}
                if sum(sections["mdna"].values()) < 200:
                    sections["mdna"] = Counter()
                if sum(sections["risk"].values()) < 15:
                    sections["risk"] = Counter()
                row = {"accession": accession, "cik": cik, "ticker": company["ticker"], "form": form,
                       "filed": filed, "risk_words": sum(sections["risk"].values()),
                       "mdna_words": sum(sections["mdna"].values())}
                earlier = prior_match(history, filed, form)
                if earlier:
                    row.update(compare(sections, earlier))
                writer.writerow(row)
                history = (history + [(filed, form, sections)])[-8:]
            file.flush()


# ---------------------------------------------------------------- analysis


def quintile_gap(rows, measure):
    """Per quarter: mean move of the least similar fifth minus the other four fifths."""
    by_quarter = defaultdict(list)
    for row in rows:
        by_quarter[row["quarter"]].append(row)
    gaps = []
    for members in by_quarter.values():
        if len(members) < 25:
            continue
        members = sorted(members, key=lambda row: row[measure])
        cut = len(members) // 5
        gaps.append(mean(row["outcome"] for row in members[:cut]) - mean(row["outcome"] for row in members[cut:]))
    if len(gaps) < 3:
        return None, None, len(gaps)
    average = mean(gaps)
    spread = sqrt(sum((gap - average) ** 2 for gap in gaps) / (len(gaps) - 1))
    return average, (average / (spread / sqrt(len(gaps))) if spread else None), len(gaps)


def loser_cut(rows, measure):
    """How much the filter removes: share of big losers (bottom tenth of moves in the quarter)
    that fall in the least similar fifth, and the average move with and without the changers."""
    by_quarter = defaultdict(list)
    for row in rows:
        by_quarter[row["quarter"]].append(row)
    flagged = losers = losers_flagged = winners = winners_flagged = 0
    kept, everyone = [], []
    for members in by_quarter.values():
        if len(members) < 25:
            continue
        by_move = sorted(members, key=lambda row: row["outcome"])
        tenth = max(1, len(members) // 10)
        loser_docs = {row["doc"] for row in by_move[:tenth]}
        winner_docs = {row["doc"] for row in by_move[-tenth:]}
        by_measure = sorted(members, key=lambda row: row[measure])
        changers = {row["doc"] for row in by_measure[: len(members) // 5]}
        flagged += len(changers)
        losers += len(loser_docs)
        winners += len(winner_docs)
        losers_flagged += len(loser_docs & changers)
        winners_flagged += len(winner_docs & changers)
        everyone += [row["outcome"] for row in members]
        kept += [row["outcome"] for row in members if row["doc"] not in changers]
    if not everyone:
        return None
    return {"losers_flagged": losers_flagged / losers, "winners_flagged": winners_flagged / winners,
            "all_mean": mean(everyone), "kept_mean": mean(kept), "n": len(everyone), "flagged": flagged}


def load_rows(study_dir: Path, sections_path: Path, controls_path: Path | None, settings):
    with sections_path.open(newline="") as file:
        sections = {row["accession"]: row for row in csv.DictReader(file)}
    rows = []
    for row in study.load_view_rows(study_dir, settings)["report_then_3_months"]:
        section = sections.get(row["doc"])
        if not section or section.get("combined_similarity", "") == "":
            continue
        values = {measure: float(section[measure]) for measure in MEASURES if section.get(measure, "") != ""}
        if "length_change" in values:
            values["length_change"] = -values["length_change"]  # higher = steadier, same sign as similarity
        base = {key: row[key] for key in ("date", "quarter", "outcome", "ticker", "cik", "doc", "period")}
        rows.append({**base, "form": section["form"], **values})
    controls = {}
    if controls_path and controls_path.exists():
        with controls_path.open(newline="") as file:
            controls = {row["accession"]: row for row in csv.DictReader(file)}
    return rows, controls, sections


def fmt(value, spec):
    return "–" if value is None else format(value, spec)


def analyze(study_dir: Path, sections_path: Path, controls_path: Path | None, settings, out: Path):
    rows, controls, sections = load_rows(study_dir, sections_path, controls_path, settings)
    found = Counter((row["form"], bool(int(row["mdna_words"] or 0)), bool(int(row["risk_words"] or 0)))
                    for row in sections.values())
    label = {"discovery": "2024–26", "holdout": "2020–23"}
    lines = [
        "# Lazy Prices, fixed: do big report rewrites flag losers?", "",
        "Risk factors (Item 1A) and MD&A only, stopwords removed, each 10-K/10-Q against the same form a "
        "year earlier. Outcome: 63-session move vs SPY starting the session after filing. **Changers** = "
        "least similar fifth within each quarter. Higher similarity is expected to be better, so a positive IC "
        "and a negative changer gap support the idea. Length change is sign-flipped so higher means steadier.", "",
        f"Filings with a year-ago match and a 3-month outcome: {len(rows)} "
        f"({sum(r['period'] == 'discovery' for r in rows)} in 2024–26, {sum(r['period'] == 'holdout' for r in rows)} "
        "in 2020–23).", "",
        "Section extraction: " + ", ".join(
            f"{form} {'MD&A' if mdna else 'no MD&A'}/{'risk' if risk else 'no risk'}: {count}"
            for (form, mdna, risk), count in sorted(found.items())) + ".", "",
        "| Measure | Period | IC | t | Changers minus rest | t | Quarters |",
        "|---|---|---|---|---|---|---|",
    ]
    csv_rows = []
    for measure in MEASURES:
        for period in ("discovery", "holdout"):
            subset = [row for row in rows if row["period"] == period and row.get(measure) is not None]
            ic, ic_t, quarters, _ = study.quarterly_ic(subset, measure, "outcome")
            gap, gap_t, _ = quintile_gap(subset, measure)
            lines.append(f"| {measure} | {label[period]} | {fmt(ic, '+.3f')} | {fmt(ic_t, '+.1f')} | "
                         f"{fmt(gap, '+.2%')} | {fmt(gap_t, '+.1f')} | {quarters} |")
            csv_rows.append({"measure": measure, "period": period, "ic": ic, "ic_t": ic_t, "changer_gap": gap,
                             "changer_gap_t": gap_t, "quarters": quarters})
    lines.append("")
    lines += ["## With size, profitability and price controls", "",
              "Within-quarter regression of the move (winsorized 1%/99%) on the similarity percentile (0 = most "
              "changed, 1 = least changed) plus controls. **Coef** is the expected move difference between the "
              "most-changed and least-changed filing.", "",
              "| Measure | Period | Model | Coef | t | Quarters |", "|---|---|---|---|---|---|"]
    for measure in ("combined_similarity", "mdna_similarity", "risk_similarity"):
        for period in ("discovery", "holdout"):
            subset = [{**row, "word_score": row[measure]} for row in rows
                      if row["period"] == period and row.get(measure) is not None]
            controlled = filing_controls.attach_controls(subset, controls) if controls else []
            for model, data, regressors in (
                    ("alone", subset, ["word_score"]),
                    ("+ size, profit, price", controlled, ["word_score", "log_market_cap", "unprofitable", "log_price"]),
                    ("+ biotech flag", controlled,
                     ["word_score", "log_market_cap", "unprofitable", "log_price", "biotech"])):
                if not data:
                    continue
                result, quarters = filing_controls.fama_macbeth(data, regressors)
                coef, t = result["word_score"]
                lines.append(f"| {measure} | {label[period]} | {model} | {fmt(coef, '+.2%')} | {fmt(t, '+.1f')} | "
                             f"{quarters} |")
    lines += ["", "## Would it cut losers?", "",
              "Dropping the least similar fifth each quarter (combined similarity):", ""]
    for period in ("discovery", "holdout"):
        result = loser_cut([row for row in rows if row["period"] == period], "combined_similarity")
        if result:
            lines.append(
                f"- {label[period]}: it would have dropped {result['losers_flagged']:.0%} of the big losers and "
                f"{result['winners_flagged']:.0%} of the big winners (20% of each if it were random). Average 3-month "
                f"move vs SPY: {result['all_mean']:+.2%} for all filings, {result['kept_mean']:+.2%} after dropping "
                f"changers.")
    lines.append("")
    (out / "lazy_prices_report.md").write_text("\n".join(lines), encoding="utf-8")
    study.write_rows(out / "lazy_prices_results.csv", csv_rows)
    return "\n".join(lines)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("collect", "analyze", "all"))
    parser.add_argument("--study", type=Path, required=True, help="Folder of a saved filing-language run")
    parser.add_argument("--controls", type=Path, help="controls.csv from a filing-controls run")
    parser.add_argument("--out", type=Path, default=Path("data/backtest/lazy_prices"))
    parser.add_argument("--config", type=Path, default=Path("config"))
    args = parser.parse_args()
    settings = load_section(args.config / "settings.yaml", "filing_language")
    if args.command in {"collect", "all"}:
        collect(args.study, args.out, settings)
    if args.command in {"analyze", "all"}:
        print(analyze(args.study, args.out / "sections.csv", args.controls, settings, args.out))


if __name__ == "__main__":
    sys.exit(main())
