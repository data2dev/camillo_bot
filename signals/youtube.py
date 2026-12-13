"""Score dated comment panels using fixed, inspectable language rules."""

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta

BUY = re.compile(
    r"\b(?:just (?:ordered|bought|purchased)|(?:i|we) (?:ordered|bought|purchased|preordered)|"
    r"(?:going to|want to|planning to|need to|where can i) (?:buy|order|purchase|get)|"
    r"in my cart|pre ordered|preordered)\b"
)
SCARCE = re.compile(r"\b(?:sold out|out of stock|restock|waitlist|hard to find|can t find)\b")
EVENT = re.compile(r"\b(?:(?:bought|booked|got) (?:\w+ ){0,3}tickets|"
                   r"going to see|seeing .{0,40} (?:opening night|release day)|opening night tickets)\b")
BEAR = re.compile(r"\b(?:not (?:buying|worth)|never buying|won t buy|wouldn t buy|do not buy|"
                  r"overpriced|returned (?:it|my)|cancel(?:led|ed) (?:my |the )?order|boycott)\b")


def normalize(text):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold()))


def term_in(text, term):
    return f" {normalize(term)} " in f" {text} "


def cues(text, terms):
    result = set()
    for sentence in re.split(r"[.!?;\n]+", text):
        sentence = normalize(sentence)
        if any(term_in(sentence, term) for term in terms):
            result.update(label for label, pattern in (
                ("purchase", BUY), ("scarcity", SCARCE), ("event", EVENT), ("bearish", BEAR),
            ) if pattern.search(sentence))
    if "bearish" in result:
        result.difference_update({"purchase", "event"})
    return result


@dataclass
class Week:
    authors: set = field(default_factory=set)
    counts: dict = field(default_factory=lambda: defaultdict(set))
    demand_channels: set = field(default_factory=set)

    @property
    def demand(self):
        return self.counts["purchase"] | self.counts["event"]


def windows(deadline, settings):
    total = settings["baseline_weeks"] + settings["review_weeks"]
    return [deadline - timedelta(weeks=total - index) for index in range(total)]


def evaluate(weeks, starts, settings, issuer_link, complete_channels):
    edge = settings["baseline_weeks"]
    if complete_channels < settings["min_complete_channels"]:
        return "insufficient_coverage", None, None, [False] * len(weeks)
    baseline = sum(len(week.authors) for week in weeks[:edge])
    baseline_demand = sum(len(week.demand) for week in weeks[:edge])
    if (baseline < settings["min_baseline_author_weeks"]
            or baseline_demand < settings["min_baseline_demand_author_weeks"]):
        return "insufficient_baseline", None, None, [False] * len(weeks)

    rate = baseline_demand / baseline
    enough = streak = 0
    has_review_coverage = False
    passed = [False] * edge
    candidate = None
    persistence = settings["persistence_weeks"]
    for week, start in zip(weeks[edge:], starts[edge:], strict=True):
        authors = len(week.authors)
        enough = enough + 1 if authors >= settings["min_weekly_authors"] else 0
        has_review_coverage |= enough >= persistence
        qualifies = (
            enough > 0 and len(week.demand) >= settings["min_weekly_demand_authors"]
            and len(week.demand_channels) >= settings["min_weekly_demand_channels"]
            and len(week.demand) / authors >= settings["min_lift"] * rate
        )
        passed.append(qualifies)
        streak = streak + 1 if qualifies else 0
        if streak == persistence and candidate is None:
            candidate = start + timedelta(weeks=1)
    if not has_review_coverage:
        return "insufficient_review", candidate, rate, passed
    if issuer_link == "comparison":
        return "comparison", candidate, rate, passed
    if not candidate:
        return "no_demand_alert", None, rate, passed
    status = "demand_alert" if issuer_link == "candidate" else "materiality_reject"
    return status, candidate, rate, passed
