# EDGAR robustness tests for the VGT baseline (pre-registered)

Written on December 14, 2026, before any of these tests were run. The rules below are locked. Every case is recorded, including skips and data failures.

The VGT baseline ([guide](vgt-earnings-baseline.md)) reported 28 wins in 43 trades from April 2024 to July 2026. These tests ask whether that result reflects the EDGAR signal or the trade itself.

## Shared definitions

- **Universe.** An issuer-month qualifies when the archived VGT scan (run 49050456025) marks it `eligible` (not in the dated top ten), its sector is Information Technology, and its prior year-end market cap is at least $10 billion. This is the same filter that selected the 43 trades.
- **Trade.** Buy at the adjusted close of the session before the 8-K Item 2.02 report date. Sell at the first session after it. A win needs a positive stock return that also beats RSP over the same dates.
- **Discovery window.** Entry on or after April 1, 2024 and exit on or before July 31, 2026.
- **Signal rule.** Three completed months against the same three months a year earlier, checked monthly. A check qualifies when current ≥ 10, prior ≥ 5 and current/prior ≥ 1.50. An alert fires on the second consecutive qualifying check, once per streak. The trade is the first Item 2.02 filing after the alert and within 183 days, with entry after the alert date. One trade per issuer and filing.
- **Edge test.** For a set of N signal trades, draw N events at random without replacement from the matching no-signal baseline pool, 20,000 times with seed 20261214. The p-value is the share of draws with at least as many wins. Report the same for mean return above RSP.
- **Pass mark.** A signal shows an edge only when its win rate is at least **10 percentage points** above the baseline pool and the one-sided permutation p-value is **below 0.05**, with **at least 20** scored trades. Fewer than 20 trades is reported as inconclusive.

## Test 1: no-signal baseline

Score every Item 2.02 report for every qualifying issuer whose trade falls inside the discovery window, signal or not. The qualifying test uses the issuer's coverage row for the month of entry. Compare the 43 signal trades with this pool, and with the pool minus those 43.

## Test 2: other companies' filings only

Pull every EDGAR full-text hit behind each monthly count, with the filer CIKs on each hit. Drop any hit whose filer list includes the target's own CIK. Apply the unchanged signal rule to the remaining hit counts.

## Test 3a: distinct filers

From the same hits, count the distinct filer CIKs across each three-month window, excluding the target. One filer counts once however many documents or mentions it has. Apply the unchanged signal rule with the same minimums (10 current, 5 prior).

## Test 3b: filing-volume normalization

Count all EDGAR filings of forms 10-K, 10-Q, 8-K, 20-F and 6-K (and their amendments) per month from the quarterly EDGAR master index. Divide each three-month hit sum by the filing volume in the same three months. The ratio test uses the normalized values, and the minimums still apply to raw hits. The year-over-year comparison already removes most seasonality, so this mainly adjusts for overall growth in filings.

## Test 4: out-of-sample run on earlier years

Rebuild the VGT universe from the VGT N-PORT portfolio publicly filed by each month, from **January 2020 through December 2023** signal dates. Public N-PORT portfolios begin in late 2019, so **2018 and 2019 cannot be built point-in-time and are recorded as skipped**. Use the same Alphabet and Meta additions. Derive the top-ten exclusion for each year by ranking the universe by the prior year-end cap estimate, the same rule as the original list. Run the frozen rule with no changes. Keep only trades whose exit is before April 1, 2024, so nothing overlaps the discovery window. Compare with the no-signal baseline pool for the same years, built the same way as Test 1.

## What would change the plan

- If the baseline pool wins about as often as the 43 trades, the EDGAR signal adds little and the result comes mainly from holding large tech stocks through earnings in this period.
- If the variants that remove self-mentions or count filers do better, the next version of the signal should use them.
- If the out-of-sample result fails the pass mark, the baseline should not be traded live.

## Addendum (December 14, 2026, 05:25 UTC): own-filing variants by form

Added after Test 2 showed that removing the target's own filings removed most of the in-sample edge. Because the idea came from seeing that result, these variants must pass on **both** the April 2024–July 2026 window and the 2020–2023 out-of-sample window to count. Passing only in-sample is reported as overfit.

Own filings are hits whose filer list includes the target's CIK, pulled with EDGAR's entity filter. The rule, minimums, trade and pass mark are unchanged.

- **Own filings, all forms**: own 10-K, 10-Q, 8-K, 20-F and 6-K documents.
- **Own 8-K only**: own 8-K documents, including exhibits such as press releases.
- **Own 10-K and 10-Q only**: own periodic reports.

As a check, the in-sample own counts from the entity filter must match the own hits in the full pulls from Test 2.
