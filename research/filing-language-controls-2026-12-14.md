# Loser words vs size, profitability and price controls (Dec 14, 2026)

Run: [Actions 49301379039](https://github.com/data2dev/camillo_bot/actions/runs/49301379039), replaying the 250-company [filing-language run](filing-language-results-2026-12-14.md). Controls at each 10-K/10-Q filing date: market cap (unadjusted close × cover-page shares), profitable or not (net income in that filing), and unadjusted share price. A fourth model adds a pharma/biotech flag (SIC 2833–2836, 8731). Found for 6,254 of 6,692 filings.

## Summary

**No: the words don't add a reliable edge once you know the company's size, profitability and share price.**

- **Words picked in 2020–23** (FDA approval, preclinical, clinical trials, product candidates, may delay…) and tested on 2024–26 separate the groups by 6.8 pp over 3 months on their own (t 2.9). With size, profitability and price controls added, that falls to 2.9 pp (t 1.4). Adding the biotech flag takes it to 1.9 pp (t 0.6).
- **Words picked in 2024–26** (reverse stock split, fractional shares, accumulated deficit, may need, preclinical studies…) show no edge on 2020–23 even before controls (t −0.1).
- **One loose end:** among small, unprofitable companies, filings with fewer loser words did better in both periods (+2.4 pp and +7.9 pp, top third minus bottom third). That's a within-bucket average with no significance test, so it's a lead to watch, not a finding.

**Practical use:** treat "small, unprofitable, low-priced, clinical-stage, recently reverse-split" as an avoid filter built from the financial data directly. The words are a stand-in for those traits.

## Full report from the run



3-month moves vs SPY after each 10-K/10-Q, 250-company sample. Controls found for 6254 of 6692 filings. Each row below is a within-quarter regression of the move (winsorized at 1%/99%) on the word score's percentile (0 = most loser-like, 1 = most winner-like), averaged across quarters. **Word coef** is the expected move difference between the most loser-like and the most winner-like filing; **t** is across quarters.

## Words picked in 2024–26, tested on 2020–23 (3695 filings)

Loser words: `stock split`, `fractional`, `reverse stock`, `investigator`, `retroactively`, `accumulated deficit`, `may need`, `fractional shares`, `current product`, `clinical programs`, `preclinical studies`, `split`

| Model | Word coef | t | Market cap coef (t) | Unprofitable coef (t) | Price coef (t) | Quarters |
|---|---|---|---|---|---|---|
| words only | -0.77% | -0.1 | – (–) | – (–) | – (–) | 16 |
| + size, profit, price | +3.04% | +0.9 | +0.004 (+1.2) | +0.007 (+0.3) | -0.019 (-1.2) | 16 |
| + biotech flag | +1.51% | +0.6 | +0.005 (+1.3) | +0.012 (+0.6) | -0.020 (-1.3) | 16 |

Top third minus bottom third by word score, inside each size × profitability bucket:

- large caps, profitable: -0.87% on average over 16 quarters
- large caps, unprofitable: -2.61% on average over 14 quarters
- small caps, profitable: -0.55% on average over 16 quarters
- small caps, unprofitable: +2.39% on average over 16 quarters

## Words picked in 2020–23, tested on 2024–26 (2559 filings)

Loser words: `fda approval`, `preclinical`, `contract research`, `preclinical studies`, `fda may`, `product candidates`, `endpoint`, `commercializing`, `investigational`, `enrollment`, `clinical trials`, `may delay`

| Model | Word coef | t | Market cap coef (t) | Unprofitable coef (t) | Price coef (t) | Quarters |
|---|---|---|---|---|---|---|
| words only | +6.83% | +2.9 | – (–) | – (–) | – (–) | 11 |
| + size, profit, price | +2.86% | +1.4 | +0.005 (+1.1) | +0.000 (+0.0) | +0.004 (+0.5) | 11 |
| + biotech flag | +1.90% | +0.6 | +0.006 (+1.3) | +0.002 (+0.1) | +0.003 (+0.4) | 11 |

Top third minus bottom third by word score, inside each size × profitability bucket:

- large caps, profitable: +0.72% on average over 11 quarters
- large caps, unprofitable: +13.80% on average over 2 quarters
- small caps, profitable: +3.56% on average over 11 quarters
- small caps, unprofitable: +7.94% on average over 11 quarters

