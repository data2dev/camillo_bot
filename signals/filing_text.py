"""Turn SEC filing HTML into plain text, language features, and term counts.

The phrase groups below were written before any filing in the study was read.
Keep them fixed for a run so the holdout check stays honest.
"""

import html
import re
from collections import Counter
from math import sqrt

HIDDEN = re.compile(
    r"<(script|style|ix:header)\b.*?</\1\s*>|<div[^>]*display:\s*none[^>]*>.*?</div>",
    re.IGNORECASE | re.DOTALL,
)
BREAKS = re.compile(r"<\s*(br|/p|/div|/tr|/li|/h\d)\b[^>]*>", re.IGNORECASE)
TAG = re.compile(r"<[^>]+>")
WORD = re.compile(r"[a-z][a-z'-]*[a-z]|[a-z]")
NUMBER = re.compile(r"\d[\d,.]*")
SENTENCE_END = re.compile(r"[.!?](?:\s|$)")
VOWEL_GROUPS = re.compile(r"[aeiouy]+")

STOPWORDS = frozenset("""
a about above after again against all also am an and any are as at be because been before being
below between both but by can could did do does doing down during each few for from further had has
have having he her here hers him his how i if in into is it its itself just me more most my no nor not
now of off on once only or other our ours out over own same she should so some such than that the their
theirs them then there these they this those through to too under until up very was we were what when
where which while who whom why will with would you your yours per company's companies company inc
""".split())

PHRASE_GROUPS = {
    "demand_strength": [
        r"\b(strong|robust|record|unprecedented|accelerating|healthy) demand\b",
        r"\brecord (revenue|revenues|sales|quarter|results|bookings|orders)\b",
        r"\bdemand (exceeded|outpaced|continues to exceed)\b",
        r"\b(supply|capacity)[- ]constrain(ed|ts?)\b",
        r"\bbacklogs?\b",
        r"\bsold out\b",
        r"\bwait ?lists?\b",
    ],
    "headwinds": [
        r"\bheadwinds?\b",
        r"\bsoftness\b",
        r"\bslowdown\b",
        r"\b(softer|weaker|lower|reduced|declining) demand\b",
        r"\bdestocking\b",
        r"\binventory (correction|digestion)\b",
        r"\bchallenging (environment|conditions|market)\b",
        r"\bdecelerat(e|ed|ing|ion)\b",
    ],
    "uncertainty": [
        r"\buncertain(ty|ties)?\b",
        r"\bunpredictab(le|ility)\b",
        r"\bvolatil(e|ity)\b",
        r"\bfluctuat(e|es|ed|ing|ion|ions)\b",
    ],
    "distress": [
        r"\bgoing concern\b",
        r"\bsubstantial doubt\b",
        r"\bmaterial weakness(es)?\b",
        r"\bimpairments?\b",
        r"\brestructuring\b",
        r"\bworkforce reductions?\b",
        r"\blayoffs?\b",
        r"\bcovenant (breach|violation|waiver)s?\b",
    ],
    "guidance_up": [
        r"\b(rais|increas)(e|es|ed|ing) (our |its |the )?(full[- ]year |annual |fiscal (year )?\d{0,4} ?)?"
        r"(guidance|outlook)\b",
    ],
    "guidance_down": [
        r"\b(lower|reduc|cut)(s|e|es|ed|ing)? (our |its |the )?(full[- ]year |annual |fiscal (year )?\d{0,4} ?)?"
        r"(guidance|outlook)\b",
        r"\bwithdr(aw|ew|awn|awing|aws) (our |its |the )?(guidance|outlook)\b",
    ],
    "ai": [
        r"\bartificial intelligence\b",
        r"\bgenerative ai\b",
        r"\bai\b",
        r"\bmachine learning\b",
    ],
    "positive_tone": [
        r"\b(strong|stronger|strongest|record|growth|grew|exceeded|exceeding|improved|improvement|improving"
        r"|momentum|outperform(ed|ing)?|achieved|success(ful|fully)?|gains?|expand(ed|ing)|favorable"
        r"|confident|confidence|excellent|exceptional|milestone|accelerat(e|ed|ing|ion))\b",
    ],
    "negative_tone": [
        r"\b(decline|declined|declining|decrease|decreased|loss|losses|weak|weaker|weakness|adverse|adversely"
        r"|difficult|challenging|challenges|unfavorable|shortfall|delay|delayed|delays|deteriorat(e|ed|ing|ion)"
        r"|litigation|disappointing|negatively|failure|failed|downturn)\b",
    ],
    "weak_modal": [r"\b(may|might|could|possibly|perhaps|appears?|uncertain)\b"],
    "strong_modal": [r"\b(will|must|always|definitely|clearly|never|highest)\b"],
}
COMPILED = {name: [re.compile(pattern) for pattern in patterns] for name, patterns in PHRASE_GROUPS.items()}


def html_to_text(raw: str) -> str:
    text = HIDDEN.sub(" ", raw)
    text = BREAKS.sub("\n", text)
    text = TAG.sub(" ", text)
    text = html.unescape(text).replace("\xa0", " ")
    return re.sub(r"[ \t\r\f\v]+", " ", text).strip()


def tokens(text: str) -> list[str]:
    return WORD.findall(text.lower())


def syllables(word: str) -> int:
    count = len(VOWEL_GROUPS.findall(word))
    if word.endswith("e") and count > 1 and not word.endswith(("le", "ee")):
        count -= 1
    return max(count, 1)


def features(text: str) -> dict[str, float]:
    lowered = text.lower()
    words = tokens(text)
    n = len(words)
    numbers = len(NUMBER.findall(text))
    sentences = max(len(SENTENCE_END.findall(text)), 1)
    result = {
        "words": n,
        "words_per_sentence": n / sentences,
        "complex_word_share": sum(syllables(word) >= 3 for word in words) / n if n else 0.0,
        "number_share": numbers / (numbers + n) if numbers + n else 0.0,
    }
    for name, patterns in COMPILED.items():
        hits = sum(len(pattern.findall(lowered)) for pattern in patterns)
        result[name] = 10_000 * hits / n if n else 0.0
    tone = result["positive_tone"] + result["negative_tone"]
    result["net_tone"] = (result["positive_tone"] - result["negative_tone"]) / tone if tone else 0.0
    return result


def term_counts(words: list[str], min_bigram_count: int = 2) -> Counter:
    counts = Counter(word for word in words if word not in STOPWORDS and len(word) > 2)
    bigrams = Counter(
        f"{first} {second}"
        for first, second in zip(words, words[1:])
        if first not in STOPWORDS and second not in STOPWORDS and len(first) > 2 and len(second) > 2
    )
    counts.update({term: count for term, count in bigrams.items() if count >= min_bigram_count})
    return counts


def cosine(first: Counter, second: Counter) -> float:
    if not first or not second:
        return 0.0
    if len(first) > len(second):
        first, second = second, first
    dot = sum(count * second.get(term, 0) for term, count in first.items())
    norm = sqrt(sum(c * c for c in first.values())) * sqrt(sum(c * c for c in second.values()))
    return dot / norm if norm else 0.0
