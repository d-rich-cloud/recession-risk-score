#!/usr/bin/env python3
"""Weekly U.S. recession-risk score (1-100; 100 = the U.S. is in a recession).

Usage:
  python3 /workspace/recession-watch/run.py            # weekly run: download, score, append history, write latest.*
  python3 /workspace/recession-watch/run.py --refit    # re-derive calibration + weights from history, rewrite backtest
  python3 /workspace/recession-watch/run.py --backfill # (re)seed history.csv with the past 52 weekly scores
  python3 /workspace/recession-watch/run.py --offline  # skip downloads, use cached data

Data: FRED CSV downloads (no key) + OECD SDMX API for the OECD Composite Leading Indicator.
Every number comes from the downloaded series; nothing is invented.
"""
import sys, os, json, glob, datetime as dt, io, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
# use the local venv (matplotlib) if present; core scoring only needs pandas + numpy
for sp in glob.glob(os.path.join(HERE, "venv", "lib", "python3*", "site-packages")):
    if sp not in sys.path:
        sys.path.append(sp)
import numpy as np
import pandas as pd
try:
    sys.path.insert(0, HERE)
    import insider as INS   # display-only SEC Form 4 insider indicator
except Exception:  # noqa
    INS = None
import warnings
warnings.filterwarnings("ignore", category=pd.errors.PerformanceWarning)

RAW = os.path.join(HERE, "data", "raw")
MODEL = os.path.join(HERE, "model.json")
HIST = os.path.join(HERE, "history.csv")
os.makedirs(RAW, exist_ok=True)

FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={}"
OECD_CLI = ("https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_CLI,"
            "/USA.M.LI...AA...H?startPeriod=1955-01&format=csvfile")

# id -> (source, description)
DOWNLOADS = {
    "T10Y3M": ("fred", "10Y minus 3M Treasury spread, daily"),
    "T10Y2Y": ("fred", "10Y minus 2Y Treasury spread, daily"),
    "GS10": ("fred", "10Y Treasury, monthly (pre-1982/1986 splice)"),
    "TB3MS": ("fred", "3M T-bill, monthly (pre-1982 splice)"),
    "BAA": ("fred", "Moody's Baa yield, monthly (pre-1986 splice)"),
    "SAHMREALTIME": ("fred", "Real-time Sahm Rule indicator"),
    "ICSA": ("fred", "Initial jobless claims, weekly SA"),
    "OECDCLI": ("oecd", "OECD Composite Leading Indicator, USA, amplitude adjusted"),
    "USALOLITONOSTSAM": ("fred", "OECD CLI on FRED (fallback only; FRED copy stopped at 2024-01)"),
    "GACDFSA066MSFRBPHI": ("fred", "Philadelphia Fed Manufacturing Survey, current general activity"),
    "IPMAN": ("fred", "Industrial production: manufacturing"),
    "RRSFS": ("fred", "Real retail and food services sales"),
    "W875RX1": ("fred", "Real personal income excluding transfer receipts"),
    "UMCSENT": ("fred", "University of Michigan consumer sentiment"),
    "DRCCLACBS": ("fred", "Credit card delinquency rate, all commercial banks (quarterly)"),
    "PERMIT": ("fred", "Building permits, new private housing units"),
    "HOUST": ("fred", "Housing starts"),
    "BAA10Y": ("fred", "Moody's Baa yield minus 10Y Treasury, daily"),
    "BAMLH0A0HYM2": ("fred", "ICE BofA US High Yield OAS (FRED only carries ~3 years)"),
    "USREC": ("fred", "NBER recession indicator (training labels)"),
}

# ---------------------------------------------------------------- download
def _fetch(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": "curl/8.14.1", "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8")

def download_all(offline=False):
    status = {}
    for sid, (src, _) in DOWNLOADS.items():
        path = os.path.join(RAW, sid + ".csv")
        if offline:
            status[sid] = "cached (offline run)" if os.path.exists(path) else "MISSING"
            continue
        err = None
        for attempt in range(3):
            try:
                txt = _fetch(OECD_CLI if src == "oecd" else FRED.format(sid))
                df = pd.read_csv(io.StringIO(txt))
                ok = (src == "oecd" and {"TIME_PERIOD", "OBS_VALUE"} <= set(df.columns) and len(df) > 100) or \
                     (src == "fred" and sid in df.columns and len(df) > 20)
                if not ok:
                    raise ValueError("unexpected file contents")
                with open(path, "w") as f:
                    f.write(txt)
                status[sid] = "ok"
                err = None
                break
            except Exception as e:  # noqa
                err = str(e)[:120]
                time.sleep(2 * (attempt + 1))
        if err:
            status[sid] = ("DOWNLOAD FAILED (%s) - using last good cached copy" % err) if os.path.exists(path) \
                else ("DOWNLOAD FAILED (%s) - no cached copy" % err)
    return status

def load(sid):
    path = os.path.join(RAW, sid + ".csv")
    if not os.path.exists(path):
        return pd.Series(dtype=float)
    df = pd.read_csv(path)
    if sid == "OECDCLI":
        df = df[["TIME_PERIOD", "OBS_VALUE"]].copy()
        df["d"] = pd.to_datetime(df["TIME_PERIOD"] + "-01")
        s = pd.Series(pd.to_numeric(df["OBS_VALUE"], errors="coerce").values, index=df["d"])
    else:
        s = pd.Series(pd.to_numeric(df[sid], errors="coerce").values, index=pd.to_datetime(df.iloc[:, 0]))
    return s.dropna().sort_index()

# ---------------------------------------------------------------- indicators
# Each indicator gives a "stress" series x (higher = more recessionary), indexed by the date the
# value would have been AVAILABLE (observation date + typical publication lag). Lags are approximate
# and the data are today's revised vintage, not real-time vintages.
#   (key, group, label, main FRED/OECD id, units of x, max staleness days)
INDICATORS = [
    ("yc_10y3m", "Yield curve", "10Y-3M spread: lowest 21-day avg in past 12 months (sign flipped)", "T10Y3M", "pp below zero", 30),
    ("yc_10y2y", "Yield curve", "10Y-2Y spread: lowest 21-day avg in past 12 months (sign flipped)", "T10Y2Y", "pp below zero", 30),
    ("sahm", "Sahm Rule", "Real-time Sahm Rule value", "SAHMREALTIME", "pp", 75),
    ("claims", "Jobless claims", "4-week avg initial claims vs its 52-week low", "ICSA", "% above low", 30),
    ("lei", "Leading index", "OECD CLI 6-month change (inverted)", "OECDCLI", "-index pts", 80),
    ("philly", "Manufacturing", "Philly Fed general activity, 3-mo avg (inverted)", "GACDFSA066MSFRBPHI", "-diffusion", 60),
    ("ipman", "Manufacturing", "Manufacturing output 6-month % change (inverted)", "IPMAN", "-%", 80),
    ("retail", "Consumer", "Real retail sales, 3-mo avg, yoy % (inverted)", "RRSFS", "-%", 80),
    ("income", "Consumer", "Real income ex transfers, 3-mo avg, yoy % (inverted)", "W875RX1", "-%", 90),
    ("sentiment", "Consumer", "Michigan sentiment 3-mo avg vs a year earlier (inverted)", "UMCSENT", "-pts", 80),
    ("ccdelinq", "Consumer", "Credit-card delinquency rate, yoy change", "DRCCLACBS", "pp", 200),
    ("permits", "Housing", "Building permits, 3-mo avg, yoy % (inverted)", "PERMIT", "-%", 80),
    ("starts", "Housing", "Housing starts, 3-mo avg, yoy % (inverted)", "HOUST", "-%", 80),
    ("baa", "Credit spreads", "Baa-10Y spread rise vs its 12-month low", "BAA10Y", "pp", 30),
    ("hy", "Credit spreads", "High-yield OAS rise vs its 12-month low (display only)", "BAMLH0A0HYM2", "pp", 30),
]
DISPLAY_ONLY = {"hy"}   # not enough history on FRED (~3 years) to weight or calibrate from recessions

def _lagged(s, days):
    s = s.copy(); s.index = s.index + pd.Timedelta(days=days); return s

def _yoy3(s, lag):
    a = s.rolling(3).mean(); return _lagged(-(a / a.shift(12) - 1) * 100, lag)

def _daily_splice(daily, monthly_pre):
    """daily series; before its first date use the monthly series forward-filled to business days."""
    if len(daily) == 0:
        start = monthly_pre.index.max() + pd.offsets.MonthEnd(0)
    else:
        start = daily.index.min()
    pre = monthly_pre[monthly_pre.index < start]
    if len(pre):
        idx = pd.bdate_range(pre.index.min(), start - pd.Timedelta(days=1))
        pre_d = pre.reindex(idx, method="ffill")
        return pd.concat([pre_d, daily]).sort_index()
    return daily

def build_signals():
    S = {k: load(k) for k in DOWNLOADS}
    raw_latest, x = {}, {}
    # Yield curves (daily; 21-trading-day mean, deepest value over the past ~12 months)
    m3 = (S["GS10"] - S["TB3MS"]).dropna()
    yc = _daily_splice(S["T10Y3M"], m3)
    x["yc_10y3m"] = _lagged(-yc.rolling(21, min_periods=10).mean().rolling(252, min_periods=120).min(), 1)
    x["yc_10y2y"] = _lagged(-S["T10Y2Y"].rolling(21, min_periods=10).mean().rolling(252, min_periods=120).min(), 1)
    x["sahm"] = _lagged(S["SAHMREALTIME"], 36)
    a = S["ICSA"].rolling(4).mean()
    x["claims"] = _lagged((a / a.shift(1).rolling(52, min_periods=40).min() - 1) * 100, 5)
    cli = S["OECDCLI"] if len(S["OECDCLI"]) else S["USALOLITONOSTSAM"]
    x["lei"] = _lagged(-(cli - cli.shift(6)), 40)
    x["philly"] = _lagged(-S["GACDFSA066MSFRBPHI"].rolling(3).mean(), 20)
    x["ipman"] = _lagged(-(S["IPMAN"] / S["IPMAN"].shift(6) - 1) * 100, 47)
    x["retail"] = _yoy3(S["RRSFS"], 46)
    x["income"] = _yoy3(S["W875RX1"], 58)
    um = S["UMCSENT"].resample("MS").last().ffill(limit=2)  # pre-1978 is quarterly
    um3 = um.rolling(3, min_periods=1).mean()
    x["sentiment"] = _lagged(-(um3 - um3.shift(12)), 28)
    x["ccdelinq"] = _lagged(S["DRCCLACBS"] - S["DRCCLACBS"].shift(4), 147)
    x["permits"] = _yoy3(S["PERMIT"], 49)
    x["starts"] = _yoy3(S["HOUST"], 49)
    cs = _daily_splice(S["BAA10Y"], (S["BAA"] - S["GS10"]).dropna())
    c21 = cs.rolling(21, min_periods=10).mean()
    x["baa"] = _lagged(c21 - c21.rolling(252, min_periods=120).min(), 1)
    h21 = S["BAMLH0A0HYM2"].rolling(21, min_periods=10).mean()
    x["hy"] = _lagged(h21 - h21.rolling(252, min_periods=120).min(), 1)
    for k in x:
        x[k] = x[k].dropna().sort_index()
    # raw observed values on the same availability timeline (for history.csv)
    lagmap = {"yc_10y3m": (yc, 1), "yc_10y2y": (S["T10Y2Y"], 1), "sahm": (S["SAHMREALTIME"], 36), "claims": (S["ICSA"], 5),
              "lei": (cli, 40), "philly": (S["GACDFSA066MSFRBPHI"], 20), "ipman": (S["IPMAN"], 47), "retail": (S["RRSFS"], 46),
              "income": (S["W875RX1"], 58), "sentiment": (um, 28), "ccdelinq": (S["DRCCLACBS"], 147),
              "permits": (S["PERMIT"], 49), "starts": (S["HOUST"], 49), "baa": (cs, 1), "hy": (S["BAMLH0A0HYM2"], 1)}
    global RAWV
    RAWV = {k: _lagged(v, l).dropna().sort_index() for k, (v, l) in lagmap.items()}
    for key, _, _, sid, _, _ in INDICATORS:
        src = "OECDCLI" if key == "lei" and len(S["OECDCLI"]) else ("USALOLITONOSTSAM" if key == "lei" else sid)
        s = S[src]
        raw_latest[key] = (src, float(s.iloc[-1]) if len(s) else None, s.index[-1].strftime("%Y-%m-%d") if len(s) else None)
    return x, raw_latest, S["USREC"]

def asof_panel(x, dates):
    """Value of each indicator known on each date (NaN if stale beyond max staleness)."""
    dates = pd.DatetimeIndex(dates)
    out = {}
    stale = {k: s for k, _, _, _, _, s in INDICATORS}
    for k, s in x.items():
        if len(s) == 0:
            out[k] = pd.Series(np.nan, index=dates); continue
        pos = s.index.searchsorted(dates, side="right") - 1
        vals = np.where(pos >= 0, s.values[np.clip(pos, 0, None)], np.nan)
        avail = np.where(pos >= 0, s.index.values[np.clip(pos, 0, None)], np.datetime64("NaT", "ns"))
        age = (dates.values - avail).astype("timedelta64[D]").astype(float)
        vals = np.where((pos >= 0) & (age <= stale[k]), vals, np.nan)
        out[k] = pd.Series(vals, index=dates)
    return pd.DataFrame(out)

# ---------------------------------------------------------------- model
def auc(pos, neg):
    pos, neg = np.asarray(pos, float), np.asarray(neg, float)
    pos, neg = pos[~np.isnan(pos)], neg[~np.isnan(neg)]
    if len(pos) < 5 or len(neg) < 5:
        return np.nan
    r = pd.Series(np.concatenate([pos, neg])).rank().values
    return (r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))

def labels(usrec, dates):
    """Monthly labels on month-end dates: rec (in NBER recession), pre (recession starts within next 12 m)."""
    u = usrec.copy(); u.index = u.index + pd.offsets.MonthEnd(0)
    u = u.reindex(dates)
    starts = [d for d, p, c in zip(usrec.index[1:], usrec.values[:-1], usrec.values[1:]) if p == 0 and c == 1]
    starts = [s + pd.offsets.MonthEnd(0) for s in starts]
    pre = pd.Series(False, index=dates)
    for s in starts:
        pre |= (dates < s) & (dates >= s - pd.DateOffset(months=12))
    rec = u == 1
    known = dates <= (usrec.index.max() + pd.offsets.MonthEnd(0) - pd.DateOffset(months=12))
    neg = (~rec) & (~pre) & known & u.notna()
    return rec & u.notna(), pre & ~rec, neg, starts

def subscores(panel, model):
    out = {}
    for k, cal in model["calibration"].items():
        if k in panel:
            out[k] = (100 * (panel[k] - cal["calm"]) / (cal["alarm"] - cal["calm"])).clip(0, 100)
    return pd.DataFrame(out, index=panel.index)

def composite(sub, model):
    gw, mw = model["group_weights"], model["member_weights"]
    groups = {}
    for g in gw:
        mem = [k for k in mw if model["calibration"][k]["group"] == g and k in sub]
        if not mem:
            continue
        w = np.array([mw[k] for k in mem]); v = sub[mem].values
        m = ~np.isnan(v)
        num = np.nansum(v * w, axis=1); den = (m * w).sum(axis=1)
        groups[g] = pd.Series(np.where(den > 0, num / np.where(den > 0, den, 1), np.nan), index=sub.index)
    G = pd.DataFrame(groups)
    w = np.array([gw[g] for g in G.columns]); v = G.values; m = ~np.isnan(v)
    den = (m * w).sum(axis=1)
    raw = np.where(den >= 0.5, np.nansum(v * w, axis=1) / np.where(den > 0, den, 1), np.nan)  # need >=50% of weight present
    raw = pd.Series(raw, index=sub.index)
    c = model["composite_calibration"]
    score = (10 + 80 * (raw - c["raw_normal_median"]) / (c["raw_recession_median"] - c["raw_normal_median"])).clip(1, 100)
    return score, raw, G

def fit(x, usrec):
    dates = pd.date_range("1967-06-30", usrec.index.max() + pd.offsets.MonthEnd(0), freq="ME")
    P = asof_panel(x, dates)
    rec, pre, neg, starts = labels(usrec, dates)
    posm = rec | pre
    cal, stats = {}, {}
    grp = {k: g for k, g, *_ in INDICATORS}
    for k in P:
        if k in DISPLAY_ONLY:
            continue
        v = P[k]
        calm = float(v[neg].median()); alarm = max(float(v[rec].median()), float(v[pre].median()))
        cal[k] = {"calm": calm, "alarm": alarm, "group": grp[k]}
        a_all = auc(v[posm], v[neg]); a_pre = auc(v[pre], v[neg]); a_rec = auc(v[rec], v[neg])
        stats[k] = {"auc": a_all, "auc_pre12": a_pre, "auc_in_rec": a_rec,
                    "first_month": str(v.dropna().index.min().date()) if v.notna().any() else None}
    # member weights within group, then group weights from AUC of the group subscore
    mw = {k: max(stats[k]["auc"] - 0.5, 0) if not np.isnan(stats[k]["auc"]) else 0 for k in cal}
    tmp = {"calibration": cal, "member_weights": mw, "group_weights": {g: 1 for g in set(grp[k] for k in cal)},
           "composite_calibration": {"raw_normal_median": 0, "raw_recession_median": 100}}
    sub = subscores(P, tmp)
    _, _, G = composite(sub, tmp)
    gstats, gw = {}, {}
    for g in G:
        a = auc(G[g][posm], G[g][neg]); gstats[g] = a; gw[g] = max(a - 0.5, 0) if not np.isnan(a) else 0
    tot = sum(gw.values()); gw = {g: w / tot for g, w in gw.items()}
    for g in G:
        mems = [k for k in mw if cal[k]["group"] == g]; t = sum(mw[k] for k in mems)
        for k in mems:
            mw[k] = mw[k] / t if t > 0 else 0
    model = {"fitted_on": dt.date.today().isoformat(), "calibration": cal, "member_weights": mw,
             "group_weights": gw, "group_auc": gstats, "indicator_stats": stats,
             "composite_calibration": {"raw_normal_median": 0, "raw_recession_median": 100}}
    sub = subscores(P, model)
    _, raw, _ = composite(sub, model)
    model["composite_calibration"] = {"raw_normal_median": float(raw[neg].median()),
                                      "raw_recession_median": float(raw[rec].median())}
    score, raw, G = composite(sub, model)
    model["composite_auc"] = auc(score[posm], score[neg])
    # per-indicator hit / false alarm stats (subscore >= 50)
    for k in cal:
        hits, leads = 0, []
        n = 0
        for s in starts:
            if s < dates[0] + pd.DateOffset(months=12):
                continue
            w = sub[k][(sub.index < s) & (sub.index >= s - pd.DateOffset(months=12))]
            if w.notna().sum() == 0:
                continue
            n += 1
            if (w >= 50).any():
                hits += 1
                leads.append(int(round((s - w[w >= 50].index[0]).days / 30.4)))
        fa = float((sub[k][neg] >= 50).mean() * 100)
        model["indicator_stats"][k].update({"recessions_covered": n, "warned_within_12m": hits,
                                            "median_lead_months": float(np.median(leads)) if leads else None,
                                            "false_alarm_pct_normal_months": fa,
                                            "median_sub_in_recession": float(sub[k][rec].median())})
    with open(MODEL, "w") as f:
        json.dump(model, f, indent=2, default=float)
    return model, dates, score, raw, sub, rec, pre, neg, starts

# ---------------------------------------------------------------- backtest report
def backtest(model, dates, score, rec, pre, neg, starts):
    rows = []
    for s in starts:
        if s < pd.Timestamp("1969-01-01"):
            continue
        def at(m):
            d = s - pd.DateOffset(months=m) + pd.offsets.MonthEnd(0)
            return float(score.get(d, np.nan))
        w = score[(score.index < s) & (score.index >= s - pd.DateOffset(months=12))]
        first = w[w >= 50].index.min() if (w >= 50).any() else None
        end = rec[(rec.index >= s)]
        end_d = end[~end].index.min()
        during = score[(score.index >= s) & (score.index < end_d)]
        rows.append({"recession_start": s.strftime("%Y-%m"), "score_12m_before": at(12), "score_6m_before": at(6),
                     "score_3m_before": at(3), "score_at_start": float(score.get(s, np.nan)),
                     "median_during": float(during.median()), "max_during": float(during.max()),
                     "first_month_ge50_in_prior_12m": first.strftime("%Y-%m") if first is not None else "none"})
    # false alarms: runs of >=3 months with score >= 50 in months that are neither recession nor pre-recession
    fa, run = [], []
    known_end = rec.index.max()
    flag = (score >= 50) & ~rec & ~pre
    for d, f in flag.items():
        if f:
            run.append(d)
        elif run:
            fa.append(run); run = []
    if run:
        fa.append(run)
    ends = [d for d, p, c in zip(rec.index[1:], rec.values[:-1], rec.values[1:]) if p and not c]
    def kind(r):
        if any(e <= r[0] <= e + pd.DateOffset(months=12) for e in ends):
            return "post-recession lag (score still elevated after NBER trough)"
        return "false alarm (no recession followed within 12 months)"
    fa = [{"from": r[0].strftime("%Y-%m"), "to": r[-1].strftime("%Y-%m"), "months": len(r),
           "peak": round(float(score[r].max()), 1), "type": kind(r)} for r in fa if len(r) >= 3]
    return pd.DataFrame(rows), fa

def chart(score, rec, path, title, weekly=None):
    try:
        import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    except Exception:
        return False
    fig, ax = plt.subplots(figsize=(13, 4.8))
    s = score.dropna()
    ax.plot(s.index, s.values, color="#1f4e79", lw=1.3, label="Recession-risk score")
    r = rec.reindex(s.index).fillna(False).astype(bool)
    ax.fill_between(s.index, 0, 100, where=r.values, color="#c0392b", alpha=0.18, step="mid", label="NBER recession")
    if weekly is not None and len(weekly):
        ax.plot(weekly.index, weekly.values, color="#e67e22", lw=1.6, label="Weekly runs / backfill")
    ax.axhline(50, color="gray", ls="--", lw=0.8)
    ax.set_ylim(0, 102); ax.set_title(title); ax.legend(loc="upper left", fontsize=8); ax.grid(alpha=0.3)
    fig.tight_layout(); fig.savefig(path, dpi=130); plt.close(fig)
    return True

# ---------------------------------------------------------------- weekly scoring
# ---------------------------------------------------------------- insider (DISPLAY-ONLY, weight 0)
INSIDER_KEYS = ["insider_value", "insider_signal"]

def insider_series():
    """DataFrame (daily) of 13-week and 52-week insider buy share + stress signal, or None if no data."""
    if INS is None:
        return None
    d = INS.load_daily()
    if len(d) == 0:
        return None
    return INS.buy_share_series(d).dropna()

def insider_at(bs, d):
    """Latest reading known on date d (data sets are quarterly, so the latest filing date can trail d)."""
    if bs is None or len(bs) == 0:
        return None
    sl = bs.loc[:min(pd.Timestamp(d), bs.index.max())]
    if len(sl) == 0:
        return None
    r = sl.iloc[-1]
    return {"insider_value": round(float(r["buy_share_13w"]), 2), "insider_signal": round(float(r["stress"]), 3),
            "insider_buy_share_52w": round(float(r["buy_share_52w"]), 2), "insider_asof": sl.index[-1].strftime("%Y-%m-%d")}

def insider_backtest(usrec, bs):
    """Monthly backtest of the insider signal on the SAME labels as the main model (does not touch model.json)."""
    dates = pd.date_range("2006-12-31", usrec.index.max() + pd.offsets.MonthEnd(0), freq="ME")
    rec, pre, neg, starts = labels(usrec, dates)
    def at(col, d):
        sl = bs.loc[:d, col]
        return float(sl.iloc[-1]) if len(sl) and sl.index[-1] >= d - pd.Timedelta(days=45) else np.nan
    sig = pd.Series([at("stress", d) for d in dates], index=dates)
    lvl = pd.Series([at("buy_share_13w", d) for d in dates], index=dates)
    posm = rec | pre
    out = {"first_month": str(sig.dropna().index.min().date()), "n_pos_months": int((posm & sig.notna()).sum()),
           "n_normal_months": int((neg & sig.notna()).sum()), "recessions_in_window": []}
    out["auc_stress_13w_vs_52w"] = {"pre12_or_in_rec": auc(sig[posm], sig[neg]), "pre12_only": auc(sig[pre], sig[neg]), "in_rec_only": auc(sig[rec], sig[neg])}
    out["auc_low_level_13w_buy_share"] = {"pre12_or_in_rec": auc(-lvl[posm], -lvl[neg]), "pre12_only": auc(-lvl[pre], -lvl[neg]), "in_rec_only": auc(-lvl[rec], -lvl[neg])}
    out["auc_by_recession"] = {}
    sc = None
    try:
        sc = pd.read_csv(os.path.join(HERE, "backtest_monthly.csv"))
        sc.index = pd.to_datetime(sc["month"] + "-01") + pd.offsets.MonthEnd(0); sc = sc["score"]
    except Exception:
        pass
    for s_ in starts:
        if s_ < pd.Timestamp("2007-01-01"):
            continue
        win = (dates < s_) & (dates >= s_ - pd.DateOffset(months=12))
        end_ = rec[rec.index >= s_]; end_d = end_[~end_].index.min()
        during = (dates >= s_) & (dates < end_d)
        def v(m):
            return float(sig.get(s_ - pd.DateOffset(months=m) + pd.offsets.MonthEnd(0), np.nan))
        out["auc_by_recession"][s_.strftime("%Y-%m")] = {"pre12_only": auc(sig[win], sig[neg]), "in_rec_only": auc(sig[during], sig[neg])}
        out["recessions_in_window"].append({"start": s_.strftime("%Y-%m"), "stress_12m_before": v(12), "stress_6m_before": v(6),
            "stress_3m_before": v(3), "stress_at_start": v(0), "median_stress_during": float(sig[during].median()),
            "max_stress_during": float(sig[during].max()), "buy_share_13w_at_start": float(lvl.get(s_ + pd.offsets.MonthEnd(0), np.nan)),
            "buy_share_13w_median_during": float(lvl[during].median())})
    out["normal_stress_median"] = float(sig[neg].median()); out["normal_stress_p90"] = float(sig[neg].quantile(0.9))
    out["normal_buy_share_13w_median"] = float(lvl[neg].median())
    fa = sig[(sig > out["normal_stress_p90"]) & ~rec & ~pre]
    yrs = fa.groupby(fa.index.year).size().to_dict()
    out["months_above_normal_p90_outside_recessions_by_year"] = {str(k): int(v) for k, v in yrs.items()}
    r = sig["2022-01":"2025-12"].dropna()
    out["window_2022_2025"] = {"max_stress": float(r.max()), "max_month": r.idxmax().strftime("%Y-%m"), "mean_stress": float(r.mean())}
    if sc is not None:
        both = pd.concat([sig, sc], axis=1, keys=["i", "s"]).dropna()
        out["corr_with_composite_score"] = float(both["i"].corr(both["s"]))
        ok = sig.notna()
        scc = sc.reindex(dates)
        out["composite_auc_same_window"] = auc(scc[posm & ok], scc[neg & ok])
    with open(os.path.join(HERE, "insider_backtest.json"), "w") as f:
        json.dump(out, f, indent=2, default=float)
    pd.DataFrame({"month": dates.strftime("%Y-%m"), "insider_stress": sig.round(2).values, "buy_share_13w": lvl.round(2).values,
                  "nber_recession": rec.astype(int).values}).to_csv(os.path.join(HERE, "insider_monthly.csv"), index=False)
    return out

def score_dates(x, model, dates):
    P = asof_panel(x, dates)
    sub = subscores(P, model)
    score, raw, G = composite(sub, model)
    V = asof_panel(RAWV, dates)
    return P, sub, score, G, V

def hist_row(d, P, sub, score, G, V, run_type):
    row = {"date": d.strftime("%Y-%m-%d"), "run_type": run_type, "score": round(float(score[d]), 1)}
    for g in G:
        row["grp_" + g.lower().replace(" ", "_")] = round(float(G[g][d]), 1) if pd.notna(G[g][d]) else None
    for key, *_ in INDICATORS:
        row[key + "_value"] = round(float(V[key][d]), 3) if pd.notna(V[key][d]) else None
        row[key + "_signal"] = round(float(P[key][d]), 3) if pd.notna(P[key][d]) else None
        if key in sub:
            row[key + "_sub"] = round(float(sub[key][d]), 1) if pd.notna(sub[key][d]) else None
    return row

def upsert_history(rows, bs=None):
    new = pd.DataFrame(rows)
    if os.path.exists(HIST):
        old = pd.read_csv(HIST)
        old = old[~old["date"].isin(new["date"])]
        new = pd.concat([old, new], ignore_index=True)
    new = new.sort_values("date").reset_index(drop=True)
    for c in INSIDER_KEYS + ["insider_asof"]:
        if c not in new.columns:
            new[c] = None
    for i in new.index:   # fill / refresh the display-only insider columns for every row
        r_ = insider_at(bs, new.loc[i, "date"])
        for c in INSIDER_KEYS + ["insider_asof"]:
            new.loc[i, c] = r_[c] if r_ else None
    for c in INSIDER_KEYS:
        new[c] = pd.to_numeric(new[c], errors="coerce")
    # trend columns: change vs the row 1 week earlier and 4 weeks earlier (nearest row on/before that date)
    dts = pd.to_datetime(new["date"])
    value_cols = ["score"] + [c for c in new.columns if c.endswith("_sub") or c.startswith("grp_")] + INSIDER_KEYS
    for c in value_cols:
        for lab, days in (("1w", 7), ("4w", 28)):
            out = []
            for i, d in enumerate(dts):
                prior = new[(dts <= d - pd.Timedelta(days=days)) & (dts > d - pd.Timedelta(days=days + 6))]
                out.append(round(new.loc[i, c] - prior.iloc[-1][c], 1) if len(prior) and pd.notna(new.loc[i, c]) and pd.notna(prior.iloc[-1][c]) else None)
            new[c + "_chg_" + lab] = out
    base = [c for c in new.columns if not c.endswith(("_chg_1w", "_chg_4w"))]
    order = []
    for c in base:
        order.append(c)
        if c in value_cols:
            order += [c + "_chg_1w", c + "_chg_4w"]
    new = new[order]
    new.to_csv(HIST, index=False)
    return new

def insider_block(bs, today, ins_status, cur):
    r = insider_at(bs, today)
    if r is None:
        return {"available": False, "status": ins_status, "weight_pct": 0.0}
    sig = bs["stress"]
    pct = float((sig < r["insider_signal"]).mean() * 100)
    def ch(c):
        v = cur.get(c)
        return None if v is None or (isinstance(v, float) and np.isnan(v)) else float(v)
    c1, c4 = ch("insider_signal_chg_1w"), ch("insider_signal_chg_4w")
    ap = lambda c: "n/a" if c is None else ("%+.1f pp" % c)
    stale = (pd.Timestamp(today) - pd.Timestamp(r["insider_asof"])).days
    summ = ("buy share of insider open-market trades is %.1f%% over the last 13 weeks vs %.1f%% over 52 weeks (stress signal %+.1f pp; "
            "%s; higher = insiders buying less than usual). Signal change %s vs 1 week, %s vs 4 weeks. "
            "Higher than %.0f%% of weeks since 2007. Data as of %s (SEC publishes quarterly, so it can trail by up to a quarter%s).") % (
            r["insider_value"], r["insider_buy_share_52w"], r["insider_signal"],
            "more cautious than usual" if r["insider_signal"] > 2 else "more bullish than usual" if r["insider_signal"] < -2 else "about normal",
            ap(c1), ap(c4), pct, r["insider_asof"], "; %d days stale now" % stale if stale > 14 else "")
    return {"available": True, "weight_pct": 0.0, "series": "SEC Form 4 (DERA Insider Transactions Data Sets), codes P and S, officers+directors",
            "buy_share_13w_pct": r["insider_value"], "buy_share_52w_pct": r["insider_buy_share_52w"], "stress_signal_pp": r["insider_signal"],
            "stress_chg_1w": c1, "stress_chg_4w": c4, "percentile_vs_history": round(pct, 1), "data_as_of": r["insider_asof"],
            "status": ins_status, "summary": summ}

def band(s):
    return ("very low" if s < 20 else "low" if s < 35 else "elevated" if s < 50 else
            "high" if s < 70 else "very high (recession-like)")

def main():
    args = set(sys.argv[1:])
    status = download_all(offline="--offline" in args)
    try:
        ins_status = INS.update_cache(offline="--offline" in args) if INS is not None else "insider module missing"
    except Exception as e:  # noqa
        ins_status = "DOWNLOAD FAILED (%s) - using last good cached copy" % str(e)[:100]
    BS = insider_series()
    x, raw_latest, usrec = build_signals()
    if "--refit" in args or not os.path.exists(MODEL):
        model, mdates, mscore, mraw, msub, rec, pre, neg, starts = fit(x, usrec)
        bt, fa = backtest(model, mdates, mscore, rec, pre, neg, starts)
        bt.to_csv(os.path.join(HERE, "backtest_recessions.csv"), index=False)
        pd.DataFrame({"month": mscore.index.strftime("%Y-%m"), "score": mscore.round(1).values,
                      "nber_recession": rec.astype(int).values}).to_csv(os.path.join(HERE, "backtest_monthly.csv"), index=False)
        with open(os.path.join(HERE, "backtest_false_alarms.json"), "w") as f:
            json.dump(fa, f, indent=2)
        chart(mscore, rec, os.path.join(HERE, "backtest_chart.png"),
              "Recession-risk score (monthly backtest, in-sample weights) vs NBER recessions")
        if BS is not None:
            insider_backtest(usrec, BS)
        try:
            import subprocess
            subprocess.run([sys.executable, os.path.join(HERE, "make_methodology.py")], check=False)
        except Exception as e:
            print("methodology.md not regenerated:", e)
    if "--insider-backtest" in args and BS is not None:
        insider_backtest(usrec, BS)
        import subprocess
        subprocess.run([sys.executable, os.path.join(HERE, "make_methodology.py")], check=False)
    with open(MODEL) as f:
        model = json.load(f)

    today = pd.Timestamp(dt.date.today())
    need_backfill = "--backfill" in args or not os.path.exists(HIST)
    dates = [today - pd.Timedelta(weeks=k) for k in range(52, -1, -1)] if need_backfill else [today]
    P, sub, score, G, V = score_dates(x, model, pd.DatetimeIndex(dates))
    rows = [hist_row(d, P, sub, score, G, V, "live" if d == today else "backfill") for d in P.index]
    H = upsert_history(rows, BS)

    cur = H[H["date"] == today.strftime("%Y-%m-%d")].iloc[-1]
    s = float(cur["score"])
    gw, mw = model["group_weights"], model["member_weights"]
    contrib = []
    for key, g, label, sid, units, _ in INDICATORS:
        if key in DISPLAY_ONLY or pd.isna(sub[key][today]):
            continue
        contrib.append((gw[g] * mw[key] * float(sub[key][today]), key, g, label))
    present = sum(gw[g] * mw[k] for k in mw for g in [model["calibration"][k]["group"]] if pd.notna(sub[k][today]))
    contrib.sort(reverse=True)
    inds = []
    for key, g, label, sid, units, _ in INDICATORS:
        src, val, asof = raw_latest[key]
        inds.append({"key": key, "group": g, "description": label, "series": src, "latest_value": val,
                     "latest_observation": asof, "signal": None if pd.isna(P[key][today]) else round(float(P[key][today]), 3),
                     "signal_units": units,
                     "subscore": None if key not in sub or pd.isna(sub[key][today]) else round(float(sub[key][today]), 1),
                     "weight_pct": 0.0 if key in DISPLAY_ONLY else round(100 * gw[g] * mw[key], 1),
                     "subscore_chg_1w": cur.get(key + "_sub_chg_1w"), "subscore_chg_4w": cur.get(key + "_sub_chg_4w")})
    def clean(v):
        return None if v is None or (isinstance(v, float) and np.isnan(v)) else v
    for i in inds:
        for k in i: i[k] = clean(i[k])
    latest = {"run_date": today.strftime("%Y-%m-%d"), "score": s, "band": band(s),
              "change_1w": clean(cur.get("score_chg_1w")), "change_4w": clean(cur.get("score_chg_4w")),
              "top_drivers": [{"indicator": k, "group": g, "description": l,
                               "share_of_score_pct": round(100 * c / max(sum(cc[0] for cc in contrib), 1e-9), 1)}
                              for c, k, g, l in contrib[:3]],
              "indicators": inds, "groups": {g: clean(round(float(G[g][today]), 1)) if pd.notna(G[g][today]) else None for g in G},
              "display_only": {"insider_form4": insider_block(BS, today, ins_status, cur)},
              "download_status": status, "weight_present_pct": round(100 * present, 1)}
    with open(os.path.join(HERE, "latest.json"), "w") as f:
        json.dump(latest, f, indent=2, default=float)

    def arrow(c, unit):
        if c is None or (isinstance(c, float) and np.isnan(c)): return "n/a (no row %s ago)" % unit
        return ("up %.1f" % c if c > 0.05 else "down %.1f" % -c if c < -0.05 else "flat") + " vs %s ago" % unit
    lines = ["# Recession-risk score - %s" % today.strftime("%a %b %d, %Y"), "",
             "**Score: %.0f / 100** (%s; 100 = recession conditions). %s, %s." % (
                 s, band(s), arrow(latest["change_1w"], "1 week").capitalize(), arrow(latest["change_4w"], "4 weeks")), "",
             "Top drivers:"]
    for c, k, g, l in contrib[:3]:
        i = next(z for z in inds if z["key"] == k)
        lines.append("- %s - %s: subscore %.0f/100 (latest %s = %s, data as of %s)" % (
            g, l, i["subscore"], i["series"], i["latest_value"], i["latest_observation"]))
    ib = latest["display_only"]["insider_form4"]
    if ib.get("available"):
        lines += ["", "Display-only (0 weight, not in the score): **Insider buying** - %s" % ib["summary"]]
    else:
        lines += ["", "Display-only (0 weight): insider buying unavailable (%s)." % ib.get("status")]
    lines += ["", "Data as of: " + "; ".join("%s %s" % (i["series"], i["latest_observation"]) for i in inds)]
    status = dict(status); status["SEC_FORM4_INSIDER"] = ins_status
    bad = {k: v for k, v in status.items() if v != "ok"}
    if bad:
        lines += ["", "Download problems (last good data used): " + "; ".join("%s: %s" % kv for kv in bad.items())]
    with open(os.path.join(HERE, "latest.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    h = H.copy(); h.index = pd.to_datetime(h["date"])
    chart(h["score"], pd.Series(dtype=bool), os.path.join(HERE, "trend_52w.png"),
          "Recession-risk score - weekly history")
    print("\n".join(lines))

if __name__ == "__main__":
    main()
