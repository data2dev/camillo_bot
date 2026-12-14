# VGT short-hold earnings baseline

The historical result comes from trading **$10B+ VGT tech issuers with sustained 1.50× growth in SEC mentions**. Buy at the close of the trading session immediately before earnings and sell at the close of the first trading session strictly after earnings.

## Universe and signal

1. At each monthly signal date, use the latest effective Vanguard Information Technology ETF (VGT) N-PORT holdings snapshot already filed by that date. Resolve holdings to issuer CIKs and combine share classes at the issuer level. The archived universe adds Alphabet and Meta, then applies the dated ten-issuer exclusion in [vgt.yaml](../config/vgt.yaml).
2. Use a market cap of **at least $10 billion** at the applicable prior year-end. The historical estimate uses that date's split-consistent close and a share count disclosed by that date. The archived VGT scan records caps for the full cohort. The baseline selects the scored Information Technology trades with a verified cap at or above the floor.
3. Count EDGAR full-text matches for each target issuer's saved search term in **10-K, 10-Q, 8-K, 20-F and 6-K** filings. The search spans **any filer in EDGAR with matching indexed documents**. A hit can come from the target's own filing, another VGT holding, or a filer outside both VGT and the S&P 500. VGT membership determines which companies can generate a trade. The form, date range and search term determine which filings count. `universe.csv` records the term used for each issuer-month, and `counts.csv` records the monthly hits used in the replay. The query terms come from the issuer-name mapping and the CIK overrides in [backtest_cases.yaml](../config/backtest_cases.yaml).
4. On the first day of each month, sum hits over the **three completed calendar months** and compare them with the corresponding three months one year earlier. A check qualifies if current hits are **at least 10**, prior hits are **at least 5**, and current divided by prior is **at least 1.50**.
5. Emit the alert on the **second consecutive qualifying monthly check**, once per streak. The recorded sustained growth ratio is the lower of the two qualifying ratios. The next streak can trigger after a check breaks the run. See [signal implementation](../signals/trends.py) and [SEC settings](../config/settings.yaml).

## Earnings trade

- In the historical replay, start with the **target company's own 8-K Item 2.02** filings. Use its first such filing dated after the alert and no more than **183 calendar days** later. The filing's report date serves as the earnings-date proxy. Use the preceding RSP trading-session close for entry and the first trading-session close strictly after the report date for exit. The alert must already be available before the entry session. For a Wednesday earnings report in an ordinary trading week, this means Tuesday close to Thursday close.
- Use adjusted stock closes for returns. Measure RSP over the same entry and exit. A trade wins when its stock return is positive and exceeds RSP's return. Score the same issuer, filing and entry once if several alerts point to it.
- For live orders, obtain the scheduled earnings date from a source published before entry. The archived 8-K report date anchors the historical replay.

## Reference result

The source scan at commit `8cd8181` used monthly signals from **January 2024 through June 2026**, with earnings and price follow-up through **December 11, 2026**. The baseline includes trades fully within **April 2024 through July 2026**. In the archive, the first entry was April 22, 2024, and the final exit was July 28, 2026.

| Measure | Archived result |
|---|---:|
| Scored trades | 43 across 33 tickers |
| Positive stock return | 29 / 43 |
| Positive stock return and beat RSP | 28 / 43 |
| Mean stock return per trade | +3.90% |
| Mean return above RSP per trade | +3.90 percentage points |
| Compounded 100% equal-weight window return | +177.97% |
| Final value from a $100 starting value | $277.97 |

The portfolio figure averages whole-trade returns within each connected overlap window and compounds the 31 window returns. A trade entering at another trade's exit close starts a separate window if there is no other overlap. Window grouping uses completed trade intervals. Gross returns assume zero cash interest and exclude trading costs. [Source VGT run](https://github.com/data2dev/camillo_bot/actions/runs/49050456025) · [Window-return reproduction](https://github.com/data2dev/camillo_bot/actions/runs/49079983830)

## Reproduce the archived result

From a checkout containing this recipe, use Python 3.12 and install [requirements.txt](../requirements.txt). Download the scored trades from the reference run, then apply the baseline selection and window aggregation. This calculation uses the saved returns and works offline after the download.

```bash
gh run download 49050456025 --repo data2dev/camillo_bot \
  --name vgt-backtest --dir data/backtest/vgt-reference

python - <<'PY'
from pathlib import Path
from statistics import mean

from backtest.sp500_report import read_csv
from backtest.tech_sizing import select_trades, window_return

rows = read_csv(Path("data/backtest/vgt-reference/trades.csv"))
trades = select_trades(rows, include_discovery=True)["Discovery comparator"]
total, windows = window_return(trades, include_touching=False)

print(f"Trades: {len(trades)} across {len({trade.ticker for trade in trades})} tickers")
print(f"Mean stock return: {mean(trade.stock_return for trade in trades):+.2%}")
print(f"Windows: {windows}, gross return: {total:+.2%}, final value: ${100 * (1 + total):.2f}")
assert len(trades) == 43
assert windows == 31
assert round(total * 100, 2) == 177.97
PY
```

Preserve the `vgt-backtest` and `vgt-universe` artifacts from the source run with the research record. The completed report contains `trades.csv`, `counts.csv`, `coverage.csv` and `market_caps.csv`. The universe artifact contains `universe.csv` and `fund_holdings.csv`, including public filing dates, accessions and holding matches.

To rebuild the index report from the saved universe and scan shards, run **SEC backtest** with `cohort=vgt`, `replay_inputs=true` and `resume_run=49050456025`. For a new collection run, select `cohort=vgt` and supply the repository's `SEC_CONTACT_EMAIL` Actions secret. The VGT settings and annual share snapshots are in [vgt.yaml](../config/vgt.yaml) and [sp500.yaml](../config/sp500.yaml). Use the source artifacts for exact historical parity because data providers can revise their coverage.
