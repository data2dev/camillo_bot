# Filing language of big winners vs big losers (registered Dec 14, 2026)

Question: do companies whose stocks go on to win big talk differently in their SEC reports than companies whose stocks go on to lose big?

Fixed before any filing was read:

- **Universe:** Nasdaq/NYSE operating companies from SEC's current ticker list, shuffled with seed 20261214. Take the first 250 that filed a 10-K in both 2019 and 2026 and at least 16 earnings 8-Ks (Item 2.02) since 2020. Blank-check companies are excluded.
- **Moves:** stock minus SPY. Earnings reaction = close before the 8-K date to the close after it. Three-month move = 63 sessions starting the session after a 10-K/10-Q is filed.
- **Big winners / big losers:** top and bottom 10% of moves within each calendar quarter.
- **Text, no look-ahead:** the last 10-K/10-Q filed strictly before the earnings 8-K (within 150 days), or the 10-K/10-Q itself for the three-month move. The earnings press release (Exhibit 99) is also compared, but only as a description, since it comes out with the move.
- **Measures:** length, sentence length, complex words, number density, hand-written phrase groups (demand strength, headwinds, uncertainty, distress, guidance raised/lowered, AI, positive/negative tone, weak/strong modal words), net tone, and similarity to the same report a year earlier ("Lazy Prices", Cohen, Malloy and Nguyen 2020). Phrase lists are in `signals/filing_text.py`.
- **Word search:** words and two-word phrases used by at least 20 companies; the 25 most over-represented among big winners and among big losers, each used by at least 8 different extreme-move companies.
- **Discovery 2024–2026, holdout 2020–2023.** Words are picked in one period and scored, unchanged, in the other. A measure "holds" only with within-quarter rank-correlation t ≥ 3 in 2024–26 and t ≥ 2, same sign, in 2020–23.

Run: Actions → SEC backtest → cohort `filing-language`.
