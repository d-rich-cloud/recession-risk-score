"""SEC Form 4 insider-transaction aggregates for the recession watch (display-only indicator).

Source: SEC DERA "Insider Transactions Data Sets" (quarterly zips, free, needs descriptive User-Agent).
Per quarter we keep one small file of DAILY counts/dollars by FILING date (so the signal is point-in-time),
for open-market purchases (code P) and sales (code S) of non-derivative securities reported on Form 4/4A
by officers or directors.
"""
import os, re, io, zipfile, time, urllib.request
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(HERE, "data", "insider")
PAGE = "https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets"
UA = "David Rich personal recession-watch dwr435@gmail.com"
os.makedirs(DIR, exist_ok=True)

def _get(url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

def quarter_links():
    """{ '2024q1': '/files/.../2024q1_form345.zip' } scraped from the SEC page (path prefix changed in 2026)."""
    lf = os.path.join(DIR, "links.txt")
    try:
        html = _get(PAGE, 60).decode("utf-8", "ignore")
        links = sorted(set(re.findall(r'/files/[a-z]+/data/insider-transactions-data-sets/\d{4}q[1-4]_form345\.zip', html)))
        if len(links) > 40:
            open(lf, "w").write("\n".join(links) + "\n")
    except Exception:
        pass
    links = open(lf).read().split() if os.path.exists(lf) else []
    return {re.search(r"(\d{4}q[1-4])", l).group(1): l for l in links}

def aggregate_zip(blob):
    z = zipfile.ZipFile(io.BytesIO(blob))
    sub = pd.read_csv(z.open("SUBMISSION.tsv"), sep="\t", dtype=str, usecols=["ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE"],
                      encoding="latin-1", on_bad_lines="skip")
    own = pd.read_csv(z.open("REPORTINGOWNER.tsv"), sep="\t", dtype=str, usecols=["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNER_RELATIONSHIP"],
                      encoding="latin-1", on_bad_lines="skip")
    tr = pd.read_csv(z.open("NONDERIV_TRANS.tsv"), sep="\t", dtype=str,
                     usecols=["ACCESSION_NUMBER", "TRANS_CODE", "TRANS_SHARES", "TRANS_PRICEPERSHARE", "EQUITY_SWAP_INVOLVED"],
                     encoding="latin-1", on_bad_lines="skip")
    sub = sub[sub["DOCUMENT_TYPE"].isin(["4", "4/A"])]
    tr = tr[tr["TRANS_CODE"].isin(["P", "S"])]
    tr = tr[~tr["EQUITY_SWAP_INVOLVED"].fillna("").str.lower().isin(["true", "1"])]
    own = own[own["RPTOWNER_RELATIONSHIP"].fillna("").str.contains("Officer|Director", case=False)]
    own = own.drop_duplicates(["ACCESSION_NUMBER", "RPTOWNERCIK"])
    # one row per transaction x qualifying owner (a filing can have several co-reporting insiders; count the filing once per owner)
    m = tr.merge(sub, on="ACCESSION_NUMBER").merge(own[["ACCESSION_NUMBER", "RPTOWNERCIK"]], on="ACCESSION_NUMBER")
    m["date"] = pd.to_datetime(m["FILING_DATE"], format="%d-%b-%Y", errors="coerce")
    m["usd"] = pd.to_numeric(m["TRANS_SHARES"], errors="coerce") * pd.to_numeric(m["TRANS_PRICEPERSHARE"], errors="coerce")
    m = m.dropna(subset=["date"])
    # keep each (filing, owner, code) once for the insider count; transactions summed for dollars
    g = m.groupby(["date", "TRANS_CODE"]).agg(n_tx=("ACCESSION_NUMBER", "size"), usd=("usd", "sum")).reset_index()
    ins = m.drop_duplicates(["date", "TRANS_CODE", "RPTOWNERCIK", "ACCESSION_NUMBER"]).groupby(["date", "TRANS_CODE"]).size().rename("n_filings").reset_index()
    g = g.merge(ins, on=["date", "TRANS_CODE"])
    w = g.pivot(index="date", columns="TRANS_CODE", values=["n_tx", "n_filings", "usd"])
    w.columns = ["%s_%s" % (a, b) for a, b in w.columns]
    return w.fillna(0).reset_index()

def update_cache(offline=False, refresh_recent=2):
    """Download any missing quarter (and re-pull the latest quarters, which are still filling). Returns status string."""
    if offline:
        return "cached (offline run)"
    try:
        links = quarter_links()
    except Exception as e:
        return "DOWNLOAD FAILED (%s) - using last good cached copy" % str(e)[:100]
    keys = sorted(links)
    recent = set(keys[-refresh_recent:])
    errs = []
    for q in keys:
        path = os.path.join(DIR, "agg_%s.csv" % q)
        if os.path.exists(path) and q not in recent:
            continue
        for attempt in range(3):
            try:
                blob = _get("https://www.sec.gov" + links[q])
                aggregate_zip(blob).to_csv(path + ".tmp", index=False)
                os.replace(path + ".tmp", path)
                break
            except Exception as e:
                if attempt == 2:
                    errs.append("%s: %s" % (q, str(e)[:60]))
                time.sleep(3 * (attempt + 1))
        time.sleep(0.3)
    return "ok" if not errs else "DOWNLOAD FAILED (%s) - using last good cached copy" % "; ".join(errs[:3])

def load_daily():
    fs = sorted(f for f in os.listdir(DIR) if f.startswith("agg_") and f.endswith(".csv"))
    if not fs:
        return pd.DataFrame()
    d = pd.concat([pd.read_csv(os.path.join(DIR, f), parse_dates=["date"]) for f in fs])
    d = d.groupby("date").sum(numeric_only=True).sort_index()
    for c in ["n_tx_P", "n_tx_S", "n_filings_P", "n_filings_S", "usd_P", "usd_S"]:
        if c not in d: d[c] = 0.0
    return d

def buy_share_series(d, short=91, long=365):
    """Daily series (filing-date based): insider buy share = P filings / (P + S filings) over trailing windows.
    Returns DataFrame with short, long windows and the stress signal = -(short - long) in percentage points
    (positive = insiders buying LESS than their usual share = more cautious)."""
    idx = pd.date_range(d.index.min(), d.index.max(), freq="D")
    d = d.reindex(idx).fillna(0)
    p = d["n_filings_P"].rolling("%dD" % short).sum(); s = d["n_filings_S"].rolling("%dD" % short).sum()
    pl = d["n_filings_P"].rolling("%dD" % long).sum(); sl = d["n_filings_S"].rolling("%dD" % long).sum()
    bs = 100 * p / (p + s); bl = 100 * pl / (pl + sl)
    out = pd.DataFrame({"buy_share_13w": bs, "buy_share_52w": bl})
    out["stress"] = -(bs - bl)
    out.loc[out.index < d.index.min() + pd.Timedelta(days=long), :] = np.nan
    return out
