#!/usr/bin/env python3
"""Writes methodology.md from model.json + backtest files (run automatically after run.py --refit)."""
import json, os
import pandas as pd
H = os.path.dirname(os.path.abspath(__file__))
m = json.load(open(os.path.join(H, "model.json")))
bt = pd.read_csv(os.path.join(H, "backtest_recessions.csv"))
fa = json.load(open(os.path.join(H, "backtest_false_alarms.json")))
mon = pd.read_csv(os.path.join(H, "backtest_monthly.csv"))
import importlib.util
spec = importlib.util.spec_from_file_location("rw_run", os.path.join(H, "run.py")); run = importlib.util.module_from_spec(spec); spec.loader.exec_module(run)
L = []
A = L.append
A("# Recession-risk score - methodology")
A("")
A("Fitted %s. Score runs 1-100, where **100 = conditions look like the U.S. is in a recession** and roughly 10 is a typical calm expansion month. Run weekly with `python3 /workspace/recession-watch/run.py`." % m["fitted_on"])
A("")
A("## Data (all free, no API key)")
A("FRED CSV downloads (`https://fred.stlouisfed.org/graph/fredgraph.csv?id=ID`) plus the OECD SDMX API for the OECD Composite Leading Indicator. Each series ID was verified by download on the fit date.")
A("")
A("| Group | Key | Series | Signal used (higher = worse) |")
A("|---|---|---|---|")
for key, g, label, sid, units, _ in run.INDICATORS:
    A("| %s | %s | %s | %s (%s) |" % (g, key, sid, label, units))
A("")
A("Substitutions and splices:")
A("- **Leading index:** The Conference Board LEI is proprietary. The Philly Fed leading index (USSLIND) stopped in Feb 2020, and FRED's copy of the OECD CLI (USALOLITONOSTSAM) stopped in Jan 2024. So the score uses the **OECD Composite Leading Indicator for the USA (amplitude adjusted), downloaded straight from the OECD SDMX API**, which is current. FRED's USALOLITONOSTSAM is only a fallback if the OECD download fails and there's no cached copy.")
A("- **Manufacturing (ISM PMI substitute):** The **Philadelphia Fed Manufacturing Survey current general activity diffusion index** (GACDFSA066MSFRBPHI, since 1968; a diffusion index like the ISM), blended with **manufacturing industrial production** (IPMAN, 6-month % change).")
A("- **Yield curve before 1982:** T10Y3M starts in 1982, so earlier months use monthly GS10 minus TB3MS. T10Y2Y starts in mid-1976 and is simply missing before that.")
A("- **Credit spreads:** FRED now carries only about 3 years of the ICE BofA high-yield OAS (BAMLH0A0HYM2, from Dec 2023). That isn't enough to calibrate against any recession, so it's shown **for display only (weight 0)**. The weighted credit signal is the Baa-10Y spread (BAA10Y daily since 1986; monthly BAA minus GS10 before that).")
A("- Real retail sales (RRSFS) start in 1992 and credit-card delinquency (DRCCLACBS, quarterly) in 1991, so they're judged only on the 2001, 2008 and 2020 recessions.")
A("- Michigan sentiment on FRED runs about a month behind the University of Michigan's own release, and it was quarterly before 1978 (forward-filled).")
A("")
A("## Method in plain words")
A("1. **Signal.** Each series is turned into a stress signal where higher means worse: for example, the lowest 10Y-3M spread over the past year (sign flipped), claims' 4-week average versus its 52-week low, or year-over-year change in permits (sign flipped). Every value is dated by when it would have been **published** (observation date plus a typical release lag: 1 day for market data, 5 for claims, about 3-7 weeks for monthly data, about 5 months for quarterly delinquencies). The data are today's revised numbers, not the original first-release vintages.")
A("2. **Labels.** NBER dates (USREC), monthly from mid-1967 on. A month is *positive* if the U.S. was in a recession or a recession began within the next 12 months. It is *normal* otherwise. The most recent 12 months are left out of training because their outcome isn't known yet.")
A("3. **Subscore 0-100.** 0 = the median signal in normal months (calm). 100 = the median signal at its worst phase: whichever is higher of the median during recessions and the median in the 12 months before them (alarm). Values in between are linear, clipped at 0 and 100.")
A("4. **Weights.** Each series' AUC is computed: the chance that a random positive month reads worse than a random normal month (0.5 = useless, 1.0 = perfect). Inside a group, members are weighted by (AUC - 0.5). Each group's weight is (its group subscore's AUC - 0.5), normalized to sum to 100%. Weighting by group keeps the four consumer series or two housing series from piling up weight just because they're correlated. Only medians and AUCs are estimated; there is no regression to overfit.")
A("5. **Composite.** The weighted average of the group subscores, using whatever groups are available that week (at least 50%% of total weight is required), is rescaled so the median normal month = 10 and the median recession month = 90, then clipped to 1-100. Raw medians: normal %.1f, recession %.1f." % (m["composite_calibration"]["raw_normal_median"], m["composite_calibration"]["raw_recession_median"]))
A("")
A("## Weights")
A("")
A("| Group | Group weight | Group AUC | Series | Weight in score | AUC (pre+in rec) | AUC 12m pre only | AUC in recession | Warned (>=50) within 12m before | Median lead (mo) | False-alarm % of normal months | Data from |")
A("|---|---|---|---|---|---|---|---|---|---|---|---|")
for g in sorted(m["group_weights"], key=lambda g: -m["group_weights"][g]):
    for k, c in m["calibration"].items():
        if c["group"] != g: continue
        s = m["indicator_stats"][k]
        A("| %s | %.1f%% | %.2f | %s | %.1f%% | %.2f | %.2f | %.2f | %d of %d | %s | %.0f%% | %s |" % (
            g, 100*m["group_weights"][g], m["group_auc"][g], k, 100*m["group_weights"][g]*m["member_weights"][k],
            s["auc"], s["auc_pre12"], s["auc_in_rec"], s["warned_within_12m"], s["recessions_covered"],
            "-" if s["median_lead_months"] is None else "%.0f" % s["median_lead_months"], s["false_alarm_pct_normal_months"], s["first_month"][:7]))
A("")
A("Composite AUC (in sample): %.2f." % m["composite_auc"])
A("")
A("## Backtest (monthly, month-end, 1967-present)")
A("Recession start = the first NBER recession month in USREC, i.e. the month after the NBER peak.")
A("")
A("| Recession start | 12m before | 6m before | 3m before | At start | Median during | Max during | First >=50 in prior 12m |")
A("|---|---|---|---|---|---|---|---|")
for _, r in bt.iterrows():
    A("| %s | %.0f | %.0f | %.0f | %.0f | %.0f | %.0f | %s |" % (r.recession_start, r.score_12m_before, r.score_6m_before, r.score_3m_before, r.score_at_start, r.median_during, r.max_during, r.first_month_ge50_in_prior_12m))
A("")
A("Spells of 3+ months at >=50 outside recessions and pre-recession windows:")
for f in fa:
    A("- %s to %s (%d months, peak %.0f): %s" % (f["from"], f["to"], f["months"], f["peak"], f["type"]))
r = mon[(mon.month >= "2022-01") & (mon.month <= "2025-12")]
A("")
A("2022-2025 (inverted yield curve, no recession): the score peaked at %.0f (%s) and averaged %.0f over 2022-2025. It ran 50+ from Aug 2022 to Jul 2023, a genuine false alarm driven mainly by the deep curve inversion plus falling housing, weak Philly Fed readings and the OECD CLI. It stayed in the 30s-40s through 2024-2025 and eased in 2026." % (
    r.score.max(), r.loc[r.score.idxmax(), "month"], r.score.mean()))
A("")
A("Charts: `backtest_chart.png` (monthly history vs NBER shading) and `trend_52w.png` (weekly history). Full monthly series: `backtest_monthly.csv`.")
A("")
A("## Limitations")
A("- **In-sample.** Weights and calibration were fit on the same 8 recessions they're tested on. With so few recessions, any model like this is fragile; treat the score as a dashboard, not a forecast probability.")
A("- **Revised data.** The backtest uses today's revised data with approximate release lags, not what was actually known at the time. Real-time readings, especially income, IP and the OECD CLI (which is smoothed and revised), would have looked noisier and later. The 52-week backfill in history.csv has the same caveat.")
A("- **Mostly confirms rather than predicts.** Most indicators fire hardest once a recession has started. Only the yield curve, and to a lesser degree housing and the CLI, give 6-12+ months of lead, and the yield curve also drove the 2022-2023 false alarm.")
A("- **Shocks.** In 2020 the score lagged (45 at the start, about 96 two months later) because a pandemic shock doesn't show up in monthly data until after it hits.")
A("- **1981.** The score was still high from the 1980 recession, dipped into the 30s, then rose again. Back-to-back recessions blur the pre-recession window.")
A("- **The score stays high after troughs** (1975, 1991, 2020) because lagging labor and credit data take time to normalize.")
A("- **Short histories.** High-yield OAS (3 years on FRED) has no weight. Retail sales and card delinquencies are judged on only 3 recessions.")
A("- Weights are frozen in `model.json` so week-to-week moves reflect data, not refitting. Re-fit (`--refit`) only after a new recession is dated, or about once a year.")
ib_path = os.path.join(H, "insider_backtest.json")
if os.path.exists(ib_path):
    ib = json.load(open(ib_path))
    f = lambda v: "n/a" if v is None or v != v else "%.2f" % v
    A("")
    A("## Display-only: corporate insider trading (SEC Form 4) - weight 0, not in the score")
    A("")
    A("**What it is.** Officers and directors must report their own open-market trades on Form 4 within two business days. The SEC publishes these as free quarterly bulk files (DERA Insider Transactions Data Sets, 2006 onward; needs a descriptive User-Agent). `insider.py` counts, by **filing date**, the Form 4/4A filings with open-market purchases (code P) and sales (code S) of non-derivative securities by an officer or director, excluding equity-swap lines. Metric: **buy share = P filings / (P + S filings)**. Signal = 13-week buy share minus 52-week buy share, sign flipped, so **positive = insiders are buying less than usual (more cautious)**. Typical buy share is about %.0f%% because insiders sell far more often than they buy." % ib["normal_buy_share_13w_median"])
    A("Dollar totals were not used: the SEC files contain price/share typos that produce absurd dollar sums, so the counts are the reliable measure.")
    A("**Live-data caveat:** the SEC posts these files quarterly, so the live reading can trail by up to a quarter (the current reading is as of the last filing date in the newest file; `latest.md` shows the date). OpenInsider and EDGAR daily indexes are fresher but are not bulk-downloadable under the SEC's fair-access rules, so they weren't scripted.")
    A("")
    A("**Backtest** (same NBER labels as the main model, monthly, %s to now; only the 2008 and 2020 recessions fall in the window, %d positive and %d normal months):" % (ib["first_month"][:7], ib["n_pos_months"], ib["n_normal_months"]))
    A("")
    A("| Test | AUC pre-12m + in recession | AUC 12m pre only | AUC in recession only |")
    A("|---|---|---|---|")
    a1 = ib["auc_stress_13w_vs_52w"]; a2 = ib["auc_low_level_13w_buy_share"]
    A("| Stress (buying less than usual = worse) | %s | %s | %s |" % (f(a1["pre12_or_in_rec"]), f(a1["pre12_only"]), f(a1["in_rec_only"])))
    A("| Low 13-week buy share (= worse) | %s | %s | %s |" % (f(a2["pre12_or_in_rec"]), f(a2["pre12_only"]), f(a2["in_rec_only"])))
    A("| (for scale) the main composite score on the same months | %s | | |" % f(ib.get("composite_auc_same_window")))
    A("")
    A("0.5 is a coin flip; below 0.5 means the signal moved the **opposite** way. By recession:")
    A("")
    A("| Recession start | Stress 12m before | 6m before | 3m before | At start | Median during | 13-wk buy share at start | median during |")
    A("|---|---|---|---|---|---|---|---|")
    for r_ in ib["recessions_in_window"]:
        A("| %s | %.1f | %.1f | %.1f | %.1f | %.1f | %.0f%% | %.0f%% |" % (r_["start"], r_["stress_12m_before"], r_["stress_6m_before"], r_["stress_3m_before"], r_["stress_at_start"], r_["median_stress_during"], r_["buy_share_13w_at_start"], r_["buy_share_13w_median_during"]))
    A("")
    w = ib["window_2022_2025"]
    A("**What happened.** Insiders did not get more cautious before either recession. They **bought more** as stocks fell: the 13-week buy share jumped from about %.0f%% in normal months to roughly 43%% around the start of 2008 and of 2020 (and stayed near 60%% in early 2009). That makes it a **coincident, contrarian** market-stress reading (insiders buying the dip), not an early warning. It was close to a coin flip in the 12 months before a recession (AUC %s), and it points the wrong way if read as 'buying less = danger' (AUC %s). During 2022-2025, when the yield curve gave its false alarm, the stress signal peaked at only %.1f pp (%s) and averaged %.1f pp, so it neither raised nor confirmed that false alarm. Its correlation with the composite score over the window is %.2f." % (ib["normal_buy_share_13w_median"], f(a1["pre12_only"]), f(a1["pre12_or_in_rec"]), w["max_stress"], w["max_month"], w["mean_stress"], ib.get("corr_with_composite_score", float("nan"))))
    A("")
    A("**Recommendation: keep it at zero weight.** Two recessions are too few to fit or trust a weight; the pre-recession lead is no better than chance; and the one pattern in the data (a buying surge during sell-offs, which would be read as 'recession-like' only if the sign were flipped after the fact) is coincident with market stress rather than ahead of it. Re-test after the next recession; give it weight only if a buy-share surge or drop shows up 3+ months before a recession start, and keep it display-only until then. It remains useful as context: a very high buy share (above about 40%) has coincided with sell-offs in 2008-09 and 2020, i.e. insiders buying the dip.")
    A("")
    A("Files: `insider.py`, `data/insider/agg_*.csv` (daily aggregates per quarter), `insider_backtest.json`, `insider_monthly.csv`. History columns: `insider_value` (13-week buy share), `insider_signal` (stress, pp) and their 1-week/4-week changes.")
open(os.path.join(H, "methodology.md"), "w").write("\n".join(L) + "\n")
print("methodology.md written")
