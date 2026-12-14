# Filing language results: big winners vs big losers (Dec 14, 2026)

Run: [Actions 49220225532](https://github.com/data2dev/camillo_bot/actions/runs/49220225532). Protocol: [filing-language-2026-12-14.md](filing-language-2026-12-14.md). 250 random companies, 7,305 earnings reactions, 6,692 three-month windows, 5,305 press releases, 0 failed downloads.

## Summary

1. **Reports filed before the move (the tradable question): no reliable difference.** None of the 17 measures passed the pre-set bar for earnings reactions or for the next 3 months. Tone, demand words, headwind words, guidance language, AI mentions and year-over-year change all look the same for future winners and future losers.
2. **The earnings press release itself: yes, but it's the news, not a signal.** On the day of the move, big winners say "raise/raising guidance" more often and use more positive and fewer negative words (net tone IC +0.07 in 2024–26, +0.10 in 2020–23, both t > 4). This arrives together with the move, so it describes the reaction rather than predicting it.
3. **The one pattern that carried across periods is the type of company, not the wording.** Words picked in 2020–23 for the 3-month outcome, then scored unchanged in 2024–26, separated the groups by 6.6 pp (top tenth −1.8% vs SPY, bottom tenth −8.4%, t +4.3). The "loser" words are all early-stage biotech and cash-burn language: *FDA approval, preclinical, clinical trials, product candidates, may delay*, plus *reverse stock split, accumulated deficit* in the 2024–26 list. Heavier hedging (weak and strong modal words) leans the same way. It is a known small-cap biotech / distressed-issuer effect, so it needs an industry and size control before it can count as a language signal.
4. **Word lists that predicted earnings reactions in-sample mostly vanished out of sample** (in-sample IC ~0.16, out-of-sample 0.02–0.05). That's the overfitting the holdout was there to catch.

## Limits

- Survivors only (companies listed today), which removes many of the worst losers.
- The year-over-year similarity measure ("Lazy Prices") came out at 0.995 for almost every filing, because raw word counts are dominated by common words. As built it can't test that idea; it needs TF-IDF weighting or section-level comparison (risk factors, MD&A).
- "Guidance up/down" and the demand phrases almost never appear in 10-K/10-Q text (median 0), so those were only testable on press releases.
- Phrase lists are hand-written, not the Loughran-McDonald dictionaries.

## Full report from the run



Random sample of 250 U.S. companies (seed 20261214, 600 candidates checked), collected 2026-12-14. 0 documents or tickers failed (see errors.csv).

Big winners and big losers are the top and bottom 10% of moves against SPY within each calendar quarter. Discovery is 2024–2026; the 2020–2023 holdout was not used to pick anything. **IC** is the average within-quarter rank correlation between the language measure and the move, and **t** is its t-stat across quarters. **Winners/Losers** are medians. Phrase rates are hits per 10,000 words.

A result counts only if it shows up in 2024–26 (|t| ≥ 3, strict because about 50 measures are tested and 2024–26 has few quarters) and again, in the same direction, in 2020–23 (|t| ≥ 2).

## Last 10-K/10-Q before the earnings release vs the reaction to that release

3104 observations in 2024–26 and 4201 in 2020–23 from 250 companies.

| Measure | Winners 24–26 | Losers 24–26 | IC 24–26 | t | IC 20–23 | t | Verdict |
|---|---|---|---|---|---|---|---|
| words | 2.01e+04 | 2.08e+04 | -0.027 | -1.6 | -0.004 | -0.2 | no difference |
| words_per_sentence | 29 | 29.2 | -0.003 | -0.1 | -0.015 | -1.1 | no difference |
| complex_word_share | 0.282 | 0.283 | -0.001 | -0.1 | +0.038 | +2.5 | only in 2020–23 |
| number_share | 0.102 | 0.0964 | +0.039 | +2.0 | +0.065 | +4.4 | only in 2020–23 |
| demand_strength | 0 | 0 | -0.015 | -0.9 | +0.017 | +1.2 | no difference |
| headwinds | 0 | 0 | +0.008 | +0.7 | +0.017 | +1.0 | no difference |
| uncertainty | 9.27 | 9.29 | -0.010 | -0.6 | -0.026 | -2.0 | only in 2020–23 |
| distress | 8.6 | 8.03 | -0.018 | -1.3 | +0.029 | +1.6 | no difference |
| guidance_up | 0 | 0 | – | – | – | – | not enough data |
| guidance_down | 0 | 0 | +0.043 | +1.0 | -0.023 | -1.8 | no difference |
| ai | 0 | 0 | +0.009 | +0.6 | +0.025 | +2.1 | only in 2020–23 |
| positive_tone | 29.4 | 30.2 | -0.011 | -0.7 | -0.001 | -0.0 | no difference |
| negative_tone | 66.4 | 68.1 | -0.013 | -0.7 | +0.028 | +1.3 | no difference |
| weak_modal | 39.4 | 39.6 | -0.034 | -1.8 | -0.033 | -1.8 | no difference |
| strong_modal | 16.4 | 18.3 | -0.053 | -2.5 | -0.067 | -5.9 | same direction in both, weak in 2024–26 |
| net_tone | -0.39 | -0.411 | +0.007 | +0.4 | -0.023 | -1.2 | no difference |
| similarity_yoy | 0.995 | 0.995 | +0.008 | +0.5 | +0.010 | +0.6 | no difference |

**Words picked in 2024–26, tested on 2020–23.** In-sample IC +0.161 (t +7.0); out-of-sample IC +0.020 (t +1.4).
Out of sample, the top tenth by word score moved -0.19% vs SPY and the bottom tenth -1.34% (spread +1.14%, 413 per side).

Winner words: `factory`, `note balance`, `shipment`, `nine-month periods`, `guiding`, `primarily driven`, `deliveries`, `york stock`, `tax returns`, `purchase order`, `liens`, `stock exchange`, `successfully integrate`, `percentage change`, `agreement incorporated`

Loser words: `agenda`, `activist`, `beneficial ownership`, `downward pressure`, `retroactively`, `stockholders`, `adaptive`, `cros`, `nasdaq capital`, `independent director`, `cash provided`, `stock split`, `non-audit services`, `neos`, `since april`

**Words picked in 2020–23, tested on 2024–26.** In-sample IC +0.153 (t +10.5); out-of-sample IC +0.052 (t +2.4).
Out of sample, the top tenth by word score moved +0.83% vs SPY and the bottom tenth -1.43% (spread +2.26%, 305 per side).

Winner words: `borrowing capacity`, `ohio`, `libor plus`, `exchange rates`, `net capital`, `facility lease`, `environment`, `debt payments`, `wherein`, `certain insurance`, `warehouses`, `automating`, `gains`, `estimated annual`, `dollar value`

Loser words: `meet demand`, `apollo`, `oral`, `opportunity`, `expended`, `depressed`, `medicine`, `espp`, `sufficient funds`, `valuation model`, `warning letters`, `share price`, `attribute`, `coronavirus pandemic`, `written`

## 10-K/10-Q vs the next 3 months (63 sessions) after it was filed

2728 observations in 2024–26 and 3964 in 2020–23 from 250 companies.

| Measure | Winners 24–26 | Losers 24–26 | IC 24–26 | t | IC 20–23 | t | Verdict |
|---|---|---|---|---|---|---|---|
| words | 2.09e+04 | 2.32e+04 | -0.025 | -0.9 | -0.006 | -0.3 | no difference |
| words_per_sentence | 29.1 | 29.5 | -0.018 | -0.8 | -0.001 | -0.1 | no difference |
| complex_word_share | 0.282 | 0.282 | +0.023 | +0.9 | +0.012 | +0.4 | no difference |
| number_share | 0.0954 | 0.0857 | +0.111 | +4.2 | +0.068 | +1.8 | same direction, weaker in holdout |
| demand_strength | 0 | 0 | -0.013 | -0.7 | +0.029 | +2.0 | no difference |
| headwinds | 0 | 0 | +0.043 | +2.1 | +0.055 | +3.3 | same direction in both, weak in 2024–26 |
| uncertainty | 9.23 | 9.42 | -0.035 | -1.3 | +0.008 | +0.4 | no difference |
| distress | 7.19 | 7.91 | -0.019 | -0.8 | +0.034 | +1.5 | no difference |
| guidance_up | 0 | 0 | – | – | – | – | not enough data |
| guidance_down | 0 | 0 | +0.022 | +0.9 | +0.012 | +0.8 | no difference |
| ai | 0 | 0 | +0.017 | +0.9 | +0.039 | +2.0 | only in 2020–23 |
| positive_tone | 29.5 | 29.8 | -0.000 | -0.0 | +0.008 | +0.3 | no difference |
| negative_tone | 66.7 | 67.8 | +0.037 | +1.7 | -0.006 | -0.2 | no difference |
| weak_modal | 39.7 | 49.1 | -0.084 | -3.2 | -0.046 | -1.8 | same direction, weaker in holdout |
| strong_modal | 18.5 | 21.6 | -0.087 | -3.1 | -0.078 | -1.8 | same direction, weaker in holdout |
| net_tone | -0.405 | -0.401 | -0.024 | -1.4 | +0.004 | +0.2 | no difference |
| similarity_yoy | 0.995 | 0.995 | -0.005 | -0.2 | -0.003 | -0.1 | no difference |

**Words picked in 2024–26, tested on 2020–23.** In-sample IC +0.190 (t +7.1); out-of-sample IC +0.108 (t +2.0).
Out of sample, the top tenth by word score moved +0.06% vs SPY and the bottom tenth +2.37% (spread -2.30%, 388 per side).

Winner words: `inventories`, `effective tax`, `borrowings`, `participating securities`, `basic earnings`, `shares purchased`, `credit facility`, `silver`, `short-term borrowings`, `securities held`, `basic diluted`, `appraisal`, `income loss`, `accounts receivable`, `hedging activities`

Loser words: `stock split`, `fractional`, `reverse stock`, `investigator`, `retroactively`, `accumulated deficit`, `may need`, `fractional shares`, `current product`, `clinical programs`, `preclinical studies`, `split`, `nasdaq capital`, `serious adverse`, `protein`

**Words picked in 2020–23, tested on 2024–26.** In-sample IC +0.152 (t +2.9); out-of-sample IC +0.114 (t +4.3).
Out of sample, the top tenth by word score moved -1.82% vs SPY and the bottom tenth -8.43% (spread +6.61%, 268 per side).

Winner words: `notes due`, `new york`, `dioxide`, `repurchases`, `reportable segments`, `billions`, `automotive`, `mix`, `margin`, `notional`, `swaps`, `vies`, `reversed`, `tables`, `retained earnings`

Loser words: `fda approval`, `preclinical`, `contract research`, `preclinical studies`, `fda may`, `product candidates`, `endpoint`, `commercializing`, `investigational`, `enrollment`, `clinical trials`, `may delay`, `therapeutics`, `research organizations`, `fda`

## Earnings press release vs the reaction to it (same day, descriptive only)

2177 observations in 2024–26 and 3128 in 2020–23 from 224 companies.

| Measure | Winners 24–26 | Losers 24–26 | IC 24–26 | t | IC 20–23 | t | Verdict |
|---|---|---|---|---|---|---|---|
| words | 2.77e+03 | 2.58e+03 | +0.052 | +3.4 | -0.027 | -1.3 | found in 2024–26, fails holdout |
| words_per_sentence | 34.3 | 34.7 | +0.022 | +1.4 | +0.001 | +0.0 | no difference |
| complex_word_share | 0.291 | 0.293 | -0.020 | -1.3 | -0.006 | -0.4 | no difference |
| number_share | 0.148 | 0.142 | +0.043 | +1.8 | +0.025 | +1.1 | no difference |
| demand_strength | 0 | 0 | -0.006 | -0.3 | +0.040 | +2.1 | only in 2020–23 |
| headwinds | 0 | 0 | -0.053 | -2.1 | -0.029 | -1.7 | same direction, weaker in holdout |
| uncertainty | 10.3 | 10.6 | +0.003 | +0.2 | +0.039 | +2.0 | no difference |
| distress | 14.2 | 6.8 | +0.030 | +1.8 | +0.002 | +0.1 | no difference |
| guidance_up | 0 | 0 | +0.068 | +3.5 | +0.074 | +3.9 | **holds in both** |
| guidance_down | 0 | 0 | – | – | -0.050 | -1.7 | not enough data |
| ai | 0 | 0 | +0.051 | +2.8 | -0.010 | -0.6 | found in 2024–26, fails holdout |
| positive_tone | 53.1 | 47.6 | +0.052 | +3.1 | +0.081 | +4.1 | **holds in both** |
| negative_tone | 75 | 81.5 | -0.053 | -3.2 | -0.058 | -2.7 | **holds in both** |
| weak_modal | 30 | 29.3 | -0.012 | -0.5 | +0.044 | +2.4 | only in 2020–23 |
| strong_modal | 17.2 | 18.4 | -0.033 | -1.5 | +0.003 | +0.2 | no difference |
| net_tone | -0.156 | -0.25 | +0.072 | +4.6 | +0.105 | +5.6 | **holds in both** |

**Words picked in 2024–26, tested on 2020–23.** In-sample IC +0.175 (t +7.7); out-of-sample IC +0.039 (t +2.0).
Out of sample, the top tenth by word score moved +0.06% vs SPY and the bottom tenth -0.35% (spread +0.41%, 305 per side).

Winner words: `table`, `webcast`, `raises`, `revenue growth`, `raising`, `adequate`, `capital`, `prepared`, `include`, `performance`, `blood`, `period`, `acquisition-related`, `comparisons`, `assets total`

Loser words: `late`, `net loss`, `delayed`, `action`, `status`, `consolidated financial`, `entered`, `debt extinguishment`, `former`, `letters`, `whole`, `accurate`, `resolution`, `safe`, `promising`

**Words picked in 2020–23, tested on 2024–26.** In-sample IC +0.202 (t +14.7); out-of-sample IC +0.032 (t +2.2).
Out of sample, the top tenth by word score moved -0.12% vs SPY and the bottom tenth -1.72% (spread +1.60%, 212 per side).

Winner words: `interruption`, `quarterly`, `construed`, `shipment`, `accessible`, `operators`, `requirement`, `year ended`, `leading`, `friday`, `open`, `collected`, `instability`, `spent`, `raising`

Loser words: `circumstances`, `transmission`, `already`, `delays`, `initiated`, `immune`, `serves`, `failure`, `loss income`, `virus`, `non-cash`, `human`, `reflect`, `area`, `light`

## Caveats

- The sample comes from companies still listed today, so firms that were delisted or went bankrupt are missing. That mostly thins out the biggest losers.
- Reactions use the close before the 8-K date to the close after it, so they include one extra day of ordinary noise. Filing dates stand in for announcement dates.
- Phrase counts are simple pattern matches on the whole filing, including the notes to the financial statements. They are not the Loughran-McDonald dictionaries.
- Industry is not controlled. Word lists can pick up sector words (for example biotech terms) when one sector happened to have a good or bad year.

