# Recession-risk score - methodology

Fitted 2026-12-10. Score runs 1-100, where **100 = conditions look like the U.S. is in a recession** and roughly 10 is a typical calm expansion month. Run weekly with `python3 /workspace/recession-watch/run.py`.

## Data (all free, no API key)
FRED CSV downloads (`https://fred.stlouisfed.org/graph/fredgraph.csv?id=ID`) plus the OECD SDMX API for the OECD Composite Leading Indicator. Each series ID was verified by download on the fit date.

| Group | Key | Series | Signal used (higher = worse) |
|---|---|---|---|
| Yield curve | yc_10y3m | T10Y3M | 10Y-3M spread: lowest 21-day avg in past 12 months (sign flipped) (pp below zero) |
| Yield curve | yc_10y2y | T10Y2Y | 10Y-2Y spread: lowest 21-day avg in past 12 months (sign flipped) (pp below zero) |
| Sahm Rule | sahm | SAHMREALTIME | Real-time Sahm Rule value (pp) |
| Jobless claims | claims | ICSA | 4-week avg initial claims vs its 52-week low (% above low) |
| Leading index | lei | OECDCLI | OECD CLI 6-month change (inverted) (-index pts) |
| Manufacturing | philly | GACDFSA066MSFRBPHI | Philly Fed general activity, 3-mo avg (inverted) (-diffusion) |
| Manufacturing | ipman | IPMAN | Manufacturing output 6-month % change (inverted) (-%) |
| Consumer | retail | RRSFS | Real retail sales, 3-mo avg, yoy % (inverted) (-%) |
| Consumer | income | W875RX1 | Real income ex transfers, 3-mo avg, yoy % (inverted) (-%) |
| Consumer | sentiment | UMCSENT | Michigan sentiment 3-mo avg vs a year earlier (inverted) (-pts) |
| Consumer | ccdelinq | DRCCLACBS | Credit-card delinquency rate, yoy change (pp) |
| Housing | permits | PERMIT | Building permits, 3-mo avg, yoy % (inverted) (-%) |
| Housing | starts | HOUST | Housing starts, 3-mo avg, yoy % (inverted) (-%) |
| Credit spreads | baa | BAA10Y | Baa-10Y spread rise vs its 12-month low (pp) |
| Credit spreads | hy | BAMLH0A0HYM2 | High-yield OAS rise vs its 12-month low (display only) (pp) |

Substitutions and splices:
- **Leading index:** The Conference Board LEI is proprietary. The Philly Fed leading index (USSLIND) stopped in Feb 2020, and FRED's copy of the OECD CLI (USALOLITONOSTSAM) stopped in Jan 2024. So the score uses the **OECD Composite Leading Indicator for the USA (amplitude adjusted), downloaded straight from the OECD SDMX API**, which is current. FRED's USALOLITONOSTSAM is only a fallback if the OECD download fails and there's no cached copy.
- **Manufacturing (ISM PMI substitute):** The **Philadelphia Fed Manufacturing Survey current general activity diffusion index** (GACDFSA066MSFRBPHI, since 1968; a diffusion index like the ISM), blended with **manufacturing industrial production** (IPMAN, 6-month % change).
- **Yield curve before 1982:** T10Y3M starts in 1982, so earlier months use monthly GS10 minus TB3MS. T10Y2Y starts in mid-1976 and is simply missing before that.
- **Credit spreads:** FRED now carries only about 3 years of the ICE BofA high-yield OAS (BAMLH0A0HYM2, from Dec 2023). That isn't enough to calibrate against any recession, so it's shown **for display only (weight 0)**. The weighted credit signal is the Baa-10Y spread (BAA10Y daily since 1986; monthly BAA minus GS10 before that).
- Real retail sales (RRSFS) start in 1992 and credit-card delinquency (DRCCLACBS, quarterly) in 1991, so they're judged only on the 2001, 2008 and 2020 recessions.
- Michigan sentiment on FRED runs about a month behind the University of Michigan's own release, and it was quarterly before 1978 (forward-filled).

## Method in plain words
1. **Signal.** Each series is turned into a stress signal where higher means worse: for example, the lowest 10Y-3M spread over the past year (sign flipped), claims' 4-week average versus its 52-week low, or year-over-year change in permits (sign flipped). Every value is dated by when it would have been **published** (observation date plus a typical release lag: 1 day for market data, 5 for claims, about 3-7 weeks for monthly data, about 5 months for quarterly delinquencies). The data are today's revised numbers, not the original first-release vintages.
2. **Labels.** NBER dates (USREC), monthly from mid-1967 on. A month is *positive* if the U.S. was in a recession or a recession began within the next 12 months. It is *normal* otherwise. The most recent 12 months are left out of training because their outcome isn't known yet.
3. **Subscore 0-100.** 0 = the median signal in normal months (calm). 100 = the median signal at its worst phase: whichever is higher of the median during recessions and the median in the 12 months before them (alarm). Values in between are linear, clipped at 0 and 100.
4. **Weights.** Each series' AUC is computed: the chance that a random positive month reads worse than a random normal month (0.5 = useless, 1.0 = perfect). Inside a group, members are weighted by (AUC - 0.5). Each group's weight is (its group subscore's AUC - 0.5), normalized to sum to 100%. Weighting by group keeps the four consumer series or two housing series from piling up weight just because they're correlated. Only medians and AUCs are estimated; there is no regression to overfit.
5. **Composite.** The weighted average of the group subscores, using whatever groups are available that week (at least 50% of total weight is required), is rescaled so the median normal month = 10 and the median recession month = 90, then clipped to 1-100. Raw medians: normal 13.6, recession 79.6.

## Weights

| Group | Group weight | Group AUC | Series | Weight in score | AUC (pre+in rec) | AUC 12m pre only | AUC in recession | Warned (>=50) within 12m before | Median lead (mo) | False-alarm % of normal months | Data from |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Yield curve | 16.1% | 0.88 | yc_10y3m | 8.2% | 0.88 | 0.90 | 0.86 | 8 of 8 | 12 | 26% | 1967-06 |
| Yield curve | 16.1% | 0.88 | yc_10y2y | 7.9% | 0.87 | 0.91 | 0.81 | 6 of 6 | 12 | 19% | 1976-12 |
| Jobless claims | 14.2% | 0.83 | claims | 14.2% | 0.83 | 0.71 | 0.96 | 4 of 8 | 10 | 5% | 1967-11 |
| Housing | 13.6% | 0.82 | permits | 6.8% | 0.82 | 0.76 | 0.89 | 6 of 8 | 6 | 8% | 1967-06 |
| Housing | 13.6% | 0.82 | starts | 6.8% | 0.82 | 0.76 | 0.88 | 6 of 8 | 8 | 8% | 1967-06 |
| Manufacturing | 13.4% | 0.81 | philly | 7.7% | 0.81 | 0.70 | 0.94 | 4 of 8 | 10 | 13% | 1968-07 |
| Manufacturing | 13.4% | 0.81 | ipman | 5.6% | 0.73 | 0.59 | 0.88 | 5 of 7 | 12 | 9% | 1972-08 |
| Leading index | 13.3% | 0.81 | lei | 13.3% | 0.81 | 0.71 | 0.93 | 7 of 8 | 8 | 12% | 1967-06 |
| Consumer | 12.2% | 0.79 | retail | 4.1% | 0.79 | 0.69 | 0.92 | 3 of 3 | 9 | 8% | 1993-04 |
| Consumer | 12.2% | 0.79 | income | 1.2% | 0.58 | 0.43 | 0.76 | 4 of 8 | 5 | 29% | 1967-06 |
| Consumer | 12.2% | 0.79 | sentiment | 3.7% | 0.76 | 0.65 | 0.89 | 5 of 8 | 3 | 15% | 1967-06 |
| Consumer | 12.2% | 0.79 | ccdelinq | 3.2% | 0.73 | 0.62 | 0.86 | 1 of 3 | 12 | 18% | 1992-05 |
| Credit spreads | 10.0% | 0.73 | baa | 10.0% | 0.74 | 0.60 | 0.89 | 5 of 8 | 8 | 11% | 1967-06 |
| Sahm Rule | 7.2% | 0.67 | sahm | 7.2% | 0.68 | 0.55 | 0.83 | 2 of 8 | 8 | 20% | 1967-06 |

Composite AUC (in sample): 0.91.

## Backtest (monthly, month-end, 1967-present)
Recession start = the first NBER recession month in USREC, i.e. the month after the NBER peak.

| Recession start | 12m before | 6m before | 3m before | At start | Median during | Max during | First >=50 in prior 12m |
|---|---|---|---|---|---|---|---|
| 1970-01 | 14 | 35 | 51 | 77 | 90 | 98 | 1969-10 |
| 1973-12 | 1 | 38 | 57 | 75 | 91 | 100 | 1973-08 |
| 1980-02 | 43 | 70 | 77 | 76 | 100 | 100 | 1979-04 |
| 1981-08 | 88 | 38 | 33 | 38 | 89 | 100 | 1980-08 |
| 1990-08 | 57 | 43 | 34 | 51 | 91 | 100 | 1989-08 |
| 2001-04 | 23 | 49 | 76 | 85 | 78 | 85 | 2000-11 |
| 2008-01 | 36 | 31 | 40 | 71 | 94 | 100 | 2007-11 |
| 2020-03 | 41 | 28 | 27 | 45 | 61 | 78 | none |

Spells of 3+ months at >=50 outside recessions and pre-recession windows:
- 1975-04 to 1975-08 (5 months, peak 100): post-recession lag (score still elevated after NBER trough)
- 1991-04 to 1991-06 (3 months, peak 78): post-recession lag (score still elevated after NBER trough)
- 2020-05 to 2020-09 (5 months, peak 96): post-recession lag (score still elevated after NBER trough)
- 2022-08 to 2023-07 (12 months, peak 63): false alarm (no recession followed within 12 months)

2022-2025 (inverted yield curve, no recession): the score peaked at 63 (2023-03) and averaged 40 over 2022-2025. It ran 50+ from Aug 2022 to Jul 2023, a genuine false alarm driven mainly by the deep curve inversion plus falling housing, weak Philly Fed readings and the OECD CLI. It stayed in the 30s-40s through 2024-2025 and eased in 2026.

Charts: `backtest_chart.png` (monthly history vs NBER shading) and `trend_52w.png` (weekly history). Full monthly series: `backtest_monthly.csv`.

## Limitations
- **In-sample.** Weights and calibration were fit on the same 8 recessions they're tested on. With so few recessions, any model like this is fragile; treat the score as a dashboard, not a forecast probability.
- **Revised data.** The backtest uses today's revised data with approximate release lags, not what was actually known at the time. Real-time readings, especially income, IP and the OECD CLI (which is smoothed and revised), would have looked noisier and later. The 52-week backfill in history.csv has the same caveat.
- **Mostly confirms rather than predicts.** Most indicators fire hardest once a recession has started. Only the yield curve, and to a lesser degree housing and the CLI, give 6-12+ months of lead, and the yield curve also drove the 2022-2023 false alarm.
- **Shocks.** In 2020 the score lagged (45 at the start, about 96 two months later) because a pandemic shock doesn't show up in monthly data until after it hits.
- **1981.** The score was still high from the 1980 recession, dipped into the 30s, then rose again. Back-to-back recessions blur the pre-recession window.
- **The score stays high after troughs** (1975, 1991, 2020) because lagging labor and credit data take time to normalize.
- **Short histories.** High-yield OAS (3 years on FRED) has no weight. Retail sales and card delinquencies are judged on only 3 recessions.
- Weights are frozen in `model.json` so week-to-week moves reflect data, not refitting. Re-fit (`--refit`) only after a new recession is dated, or about once a year.

## Display-only: corporate insider trading (SEC Form 4) - weight 0, not in the score

**What it is.** Officers and directors must report their own open-market trades on Form 4 within two business days. The SEC publishes these as free quarterly bulk files (DERA Insider Transactions Data Sets, 2006 onward; needs a descriptive User-Agent). `insider.py` counts, by **filing date**, the Form 4/4A filings with open-market purchases (code P) and sales (code S) of non-derivative securities by an officer or director, excluding equity-swap lines. Metric: **buy share = P filings / (P + S filings)**. Signal = 13-week buy share minus 52-week buy share, sign flipped, so **positive = insiders are buying less than usual (more cautious)**. Typical buy share is about 27% because insiders sell far more often than they buy.
Dollar totals were not used: the SEC files contain price/share typos that produce absurd dollar sums, so the counts are the reliable measure.
**Live-data caveat:** the SEC posts these files quarterly, so the live reading can trail by up to a quarter (the current reading is as of the last filing date in the newest file; `latest.md` shows the date). OpenInsider and EDGAR daily indexes are fresher but are not bulk-downloadable under the SEC's fair-access rules, so they weren't scripted.

**Backtest** (same NBER labels as the main model, monthly, 2007-01 to now; only the 2008 and 2020 recessions fall in the window, 44 positive and 183 normal months):

| Test | AUC pre-12m + in recession | AUC 12m pre only | AUC in recession only |
|---|---|---|---|
| Stress (buying less than usual = worse) | 0.34 | 0.47 | 0.19 |
| Low 13-week buy share (= worse) | 0.25 | 0.45 | 0.02 |
| (for scale) the main composite score on the same months | 0.86 | | |

0.5 is a coin flip; below 0.5 means the signal moved the **opposite** way. By recession:

| Recession start | Stress 12m before | 6m before | 3m before | At start | Median during | 13-wk buy share at start | median during |
|---|---|---|---|---|---|---|---|
| 2008-01 | 3.1 | -1.1 | -8.9 | -10.7 | -6.4 | 43% | 43% |
| 2020-03 | 5.1 | -0.1 | 2.3 | -9.2 | -10.2 | 43% | 45% |

**What happened.** Insiders did not get more cautious before either recession. They **bought more** as stocks fell: the 13-week buy share jumped from about 27% in normal months to roughly 43% around the start of 2008 and of 2020 (and stayed near 60% in early 2009). That makes it a **coincident, contrarian** market-stress reading (insiders buying the dip), not an early warning. It was close to a coin flip in the 12 months before a recession (AUC 0.47), and it points the wrong way if read as 'buying less = danger' (AUC 0.34). During 2022-2025, when the yield curve gave its false alarm, the stress signal peaked at only 8.3 pp (2024-02) and averaged -0.2 pp, so it neither raised nor confirmed that false alarm. Its correlation with the composite score over the window is -0.21.

**Recommendation: keep it at zero weight.** Two recessions are too few to fit or trust a weight; the pre-recession lead is no better than chance; and the one pattern in the data (a buying surge during sell-offs, which would be read as 'recession-like' only if the sign were flipped after the fact) is coincident with market stress rather than ahead of it. Re-test after the next recession; give it weight only if a buy-share surge or drop shows up 3+ months before a recession start, and keep it display-only until then. It remains useful as context: a very high buy share (above about 40%) has coincided with sell-offs in 2008-09 and 2020, i.e. insiders buying the dip.

Files: `insider.py`, `data/insider/agg_*.csv` (daily aggregates per quarter), `insider_backtest.json`, `insider_monthly.csv`. History columns: `insider_value` (13-week buy share), `insider_signal` (stress, pp) and their 1-week/4-week changes.
