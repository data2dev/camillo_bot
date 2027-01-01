# Walk-forward test: Wikipedia + Google Trends year over year

Updated 2027-01-01 00:42 UTC. Protocol: `research/walk-forward-plan-2026-12-14.md`. Trade = Wikipedia 28-day views ≥ 1.5× last year **and** Trends last 4 weeks ≥ 1.5× last year. Excess = stock minus SPY, entry close to first reaction close.

## Results

| Cohort | Group | Events | Beat SPY | Mean excess | Median excess |
|---|---|---|---|---|---|
| All | Trade (both rose) | 0 | – | – | – |
| All | Wikipedia only | 0 | – | – | – |
| All | Wikipedia below rule | 5 | 3 (60%) | +0.69% | +0.28% |
| All | Trends file missing | 0 | – | – | – |
| Core 15 | Trade (both rose) | 0 | – | – | – |
| Core 15 | Wikipedia only | 0 | – | – | – |
| Core 15 | Wikipedia below rule | 0 | – | – | – |
| Core 15 | Trends file missing | 0 | – | – | – |
| Automated | Trade (both rose) | 0 | – | – | – |
| Automated | Wikipedia only | 0 | – | – | – |
| Automated | Wikipedia below rule | 5 | 3 (60%) | +0.69% | +0.28% |
| Automated | Trends file missing | 0 | – | – | – |

Trades vs other scored events, one-sided permutation p = 1.000; trade win rate vs 50%, binomial p = 1.000.

**Verdict:** Inconclusive until 20 trades are scored (0 so far).

## Status counts

| Status | Decision / reason | Events |
|---|---|---|
| no_articles | no_articles | 2 |
| registered | registered | 6 |
| scored | no_trade_wiki | 5 |

## Decided events

| Event | Cohort | Terms | Wikipedia YoY | Trends YoY | Decision | Excess | Status |
|---|---|---|---|---|---|---|---|
| DRI_2026-12-18 | auto | Olive Garden, Darden Restaurants | 0.7999 |  | no_trade_wiki | +4.51% | scored |
| CTAS_2026-12-17 | auto | Cintas | 0.8305 |  | no_trade_wiki | +0.28% | scored |
| GIS_2026-12-17 | auto | Häagen-Dazs, General Mills, Betty Crocker | 0.7264 |  | no_trade_wiki | -1.62% | scored |
| KMX_2026-12-17 | auto | CarMax | 0.4961 |  | no_trade_wiki | +10.60% | scored |
| NKE_2026-12-17 | auto | Nike | 0.7367 |  | no_trade_wiki | -10.31% | scored |

## Registered, awaiting decision (6)

| Event | Entry close | Terms | Product source |
|---|---|---|---|
| ACI_2027-01-06 | 2027-01-05 | Albertsons, Jewel-Osco, Acme Markets | wikidata: Albertsons (company), Jewel-Osco (subsidiary), Acme Markets (subsidiary) |
| CAG_2027-01-06 | 2027-01-05 | Chef Boyardee, Conagra Brands, Slim Jim | wikidata: Chef Boyardee (owned), Conagra Brands (company), Slim Jim (snack food) (owned) |
| PSMT_2027-01-06 | 2027-01-05 | PriceSmart | wikidata: PriceSmart (company) |
| STZ_2027-01-06 | 2027-01-05 | Wine, Constellation Brands | wikidata: Wine (product), Constellation Brands (company) |
| LW_2027-01-07 | 2027-01-06 | Lamb Weston | wikidata: Lamb Weston (company) |
| HELE_2027-01-14 | 2027-01-13 | Helen of Troy Limited, OXO | wikidata: Helen of Troy Limited (company), OXO (kitchen utensils brand) (subsidiary) |
