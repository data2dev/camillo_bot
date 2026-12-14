# Walk-forward test of the Wikipedia + Google Trends rule: pre-registered plan (Dec 14, 2026)

This plan was committed before the workflow registered any live event. The rule, universe, product lookup and statistics below are frozen. Settings are in [config/walkforward.yaml](../config/walkforward.yaml), and the code is in `walkforward/`.

## Why

In the [Trends check of the 34 year-over-year Wikipedia signals](trends-check-of-wikipedia-yoy-signals-2026-12-14.md), events where Google Trends also rose 1.5× or more beat SPY 5 of 7 times (mean +10.4% excess, permutation p = 0.03), against −1.7% for the 27 Wikipedia-only signals. Those 7 came from 5 companies, one trade drove much of the mean, and the 34-event pool had been examined three times. The only fair test left is on events the rule has not seen.

## Rule (frozen)

For each earnings release, entry is the close of the last session before the scheduled date.

1. **Wikipedia:** the mean daily English Wikipedia views (all-access, user agent, canonical article plus its redirects, articles summed) over the 28 days ending the day before entry is at least **1.5×** the mean over the same 28 days 365 days earlier. Identical to variant 4 of the pageviews backtest.
2. **Google Trends:** only checked when the Wikipedia rule fires. A Google Trends Explore CSV, United States, Web Search, All categories, a 400-day range ending the day before entry, all of the event's terms in one chart and summed. The mean of the last 4 complete weeks is at least **1.5×** the mean of the 4 weeks starting exactly 52 weeks earlier. "<1" counts as 0. Identical to the manual check.
3. **Trade:** both fire. Hypothetical long from the entry close to the first close that can react to the release, minus SPY over the same closes.

## Events

- **Calendar:** the Nasdaq earnings calendar, read for the next 14 calendar days on every run.
- **Universe:** U.S. 10-K/10-Q and 8-K filers on SEC EDGAR with a consumer SIC code (food and beverages, apparel, cosmetics, footwear, household goods, toys and sporting goods, retail and restaurants, hotels, personal services, recreation) and a Nasdaq-listed market cap from $0.5B to $100B. The 15 companies of the pageviews backtest are always included (the **core** cohort). Everything else is the **automated** cohort.
- **Registration:** an event counts only if it is registered at least 2 sessions before its entry close. Later finds are recorded as `late_registration` and not scored. If Nasdaq moves a date, the old event is marked `date_moved` and the new one is registered under the same lead-time rule.

## Product names (frozen at registration)

- **Core cohort:** the hand-picked articles and Trends terms from the backtest and the manual check (Hoka + UGG for DECK, elf cosmetics for ELF, and so on).
- **Automated cohort:** Wikidata is searched for the company (matched by its SEC CIK) and the items linked to it as brand, subsidiary, owned item, product or manufactured item, keeping current links only (no end time, not deprecated), items with an English Wikipedia article, and no people (up to 25, in that order of relation). Each is ranked by its total views over the 365 days before registration. The top article is kept, plus up to two more with at least 25% of its views. The Trends terms are those article titles without a trailing disambiguator such as "(company)" or a legal suffix such as ", Inc.". The articles, redirects and terms are written to the ledger at registration and never changed for that event.

## Decision timeline

- **The session before entry:** a heads-up check with the data available so far. If pageviews are already 1.4× or more, a GitHub issue asks for the Trends file early.
- **Entry day:** the final Wikipedia check uses views through the day before entry. If it fires, the issue (opened then if not already) links the exact Trends chart and an upload page. A Trends file counts only if it is committed to the `walkforward-data` branch before **3:45 p.m. ET on the entry day**, by its commit time. Otherwise the event is recorded as `trends_missing`.
- **After the release:** the Item 2.02 8-K nearest the scheduled date (within 3 days) gives the release time from its SEC acceptance time: before 9:30 a.m. ET reacts at that day's close, at or after 4:00 p.m. ET at the next session's close, anything during market hours is `ambiguous_timing`. If the 8-K shows the entry should have been a different session, the event is `date_changed` and not counted. Prices are Yahoo Finance adjusted closes.

Every event is kept, with its reason when it is skipped.

## Analysis

- **Primary test:** the mean excess return of trades against all other scored events with a Wikipedia decision (Wikipedia-only plus Wikipedia below rule), one-sided permutation p-value, 10,000 shuffles, seed 20261214. The rule is **supported** if, once at least **20 trades** are scored, p < 0.05 and the trades' mean excess is positive. Before 20 trades the report says inconclusive.
- **Also reported:** trade win rate against 50% (binomial), and every group (trade, Wikipedia only, Wikipedia below rule, Trends missing) split by core and automated cohorts.
- **Exploratory, not part of the rule:** the Google Trends "Trending now" RSS feed for the U.S. is logged on every run, and matches against open events' terms are recorded. The feed lists only the searches spiking right now, without history, so it cannot measure year-over-year interest. It is logged to see whether trending appearances add anything later.

## Known limits

- The Trends step needs one manual CSV download per Wikipedia signal. Google's public interfaces offer no compliant automated way to get year-over-year values: the RSS feed has no history, and the official Google Trends API is an invite-only alpha. If access to that API is granted, it can replace the download without changing the rule, provided its values are scored the same way.
- Pageviews and Trends both rise with news, controversy and stock moves, not only demand.
- Automated product lookup depends on Wikidata coverage and will sometimes measure the wrong article. It is frozen anyway, because hand-fixing terms after seeing the data would break the test. Mapping errors are visible in the ledger.
- Upload times are taken from the commit time on GitHub. Uploading through the GitHub web page keeps those times trustworthy.
