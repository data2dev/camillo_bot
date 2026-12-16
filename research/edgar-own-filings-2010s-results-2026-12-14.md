# Results: own-filings rule on 2010–2019 tech

[Plan](edgar-own-filings-2010s-plan-2026-12-14.md) · [Run](https://github.com/data2dev/camillo_bot/actions/runs/49347938554)

**The rule fails on the 2010s.** 40 of 90 trades won and beat RSP (44%), against 459 of 934 (49%) for every earnings report from the same stocks with no signal. p = 0.86 for wins and 0.71 for the mean.

| Group | Trades | Won (vs RSP) | Mean return | Median return | Mean vs RSP | Worst trade | Won (vs VGT) | Mean vs VGT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Own filings, all forms | 90 | 40 (44%) | +0.08% | −0.16% | −0.10 pp | −16.25% | 39 (43%) | −0.19 pp |
| No-signal pool | 934 | 459 (49%) | +0.31% | +0.35% | +0.25 pp | −28.02% | 451 (48%) | +0.16 pp |

No single year has 20 trades. Only 2014, 2015 and 2017 have win rates above 50%, and all three have negative mean returns vs RSP.

## Coverage

- Own-filing pulls were complete for all 6,480 issuer-months from September 2008 to November 2019, so EDGAR full-text search covered the period.
- 48 issuers qualified ($10B+, top ten removed). Caps were known for 4,922 of 6,448 tech issuer-months.
- Survivorship: S&P 500 member-months without a dated CIK and sector fall from 1,955 of 5,979 in 2010 to 320 of 6,012 in 2019. These are mostly companies that left the index before December 2019, so the 2010s universe leans toward survivors. That would normally flatter a long-only result, which makes the miss more telling.

## What it means

Across three windows the rule went 58% (2024–26), 61% (2020–23) and 44% (2010–19), against baselines of 46%, 48% and 49%. The edge appears only after 2020. That is consistent with a recent-regime effect, or with the rule having been chosen on data that overlaps the later years. It does not look like a stable signal.
