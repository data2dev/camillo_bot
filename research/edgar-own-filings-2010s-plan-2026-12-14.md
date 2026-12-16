# Own-filings rule on 2010–2019 tech (pre-registered)

Written on December 14, 2026, before any data for these years was pulled. This is a fresh out-of-sample test of the **Own filings, all forms** rule from the [robustness tests](edgar-robustness-2026-12-14.md). None of these years were used to choose the rule. The rule, trade, benchmark, baseline and pass mark are unchanged.

## Data coverage

- **EDGAR full-text search** covers filings from 2001 onward, so own-filing counts are available for the whole window. The run reports the pull status for every issuer-month, so any gap will show.
- **VGT holdings are not available.** VGT's public N-PORT portfolios start in late 2019. The universe instead uses the closest point-in-time source the repo already has: historical **S&P 500 membership** by month ([fja05680/sp500](https://github.com/fja05680/sp500)).
- **Sector and CIK** come from the earliest dated constituent snapshots the repo uses (December 2019 onward). Companies that left the S&P 500 before then usually have no snapshot. They are recorded as unresolved rather than guessed. This is a survivorship bias that favors companies that were still around in 2019, and the run reports how many member-months it affects.
- **Sector is the December 2019 GICS sector or later**, not the sector in each year. Alphabet and Meta (Facebook) are added as in the VGT rule. Game publishers that moved to Communication Services in 2018 are left out.

## Universe and dates

- Each month, S&P 500 members classed as Information Technology, plus Alphabet and Meta.
- Market cap of at least **$10 billion** at the prior year-end, from SEC share counts and the year-end close. The **top ten** issuers by that cap are removed each year, ranked within this tech universe.
- Signals from **January 2010 through December 2019**, with entry on or before December 31, 2019, so nothing overlaps the 2020–2023 holdout. Own-filing counts start in September 2008 to warm up the 12-month comparison.

## Rule and trade (unchanged)

- Count the target's own 10-K, 10-Q, 8-K, 20-F and 6-K documents that mention its search term each month. Alert on the second consecutive monthly check where the latest three months have at least 10 hits, the same months a year earlier have at least 5, and the ratio is at least 1.50×.
- Trade the first Item 2.02 report within 183 days of the alert. Buy at the close of the session before the report date and sell at the close of the first session after it. A win needs a gain that also beats RSP.
- **Baseline:** every Item 2.02 report from a qualifying issuer with entry in the same window.

## Pass mark

At least 20 scored trades, a win rate at least 10 points above the no-signal pool, and a one-sided permutation p below 0.05 (20,000 draws, seed 20261214). The report also shows mean and median return, mean vs RSP and the worst trade, broken down by year.

**Tech-sector check.** The same trades and pool are also measured against **VGT** over the same two closes (wins, mean and median excess). The no-signal pool already holds the same stocks on the same kind of days, so it is the main control for a tech-sector effect. The VGT comparison shows the result in ETF terms. It is reported, not used for the pass mark.
