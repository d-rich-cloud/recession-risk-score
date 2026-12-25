# U.S. Recession-Risk Score

A Python project that turns free public economic data into a weekly **recession-risk score from 1 to 100**, where 100 means conditions look like the U.S. is in a recession and about 10 is a typical calm month.

**Status:** Working. The score is refreshed weekly, and the latest reading is saved in [`latest.md`](latest.md).

Built by David W. Rich, Retired U.S. Air Force Master Sergeant.

![Monthly backtest of the score against NBER recessions](docs/images/backtest-chart.svg)

![Weekly score over the past year](docs/images/trend-52-weeks.svg)

## What it does

- Downloads public data from FRED and the OECD, with no API key needed.
- Builds stress signals from eight groups of indicators: the yield curve, the Sahm Rule, jobless claims, a leading index, manufacturing, consumer data, housing, and credit spreads.
- Scores each signal from 0 to 100 against its typical calm and recession readings, then combines them with weights based on how well each group separated recession periods from normal periods in the past.
- Adds a display-only corporate insider-trading indicator from SEC Form 4 data. It has zero weight in the score.
- Writes the latest score, the weekly history, and charts.

## Why I built it

I wanted a simple, repeatable way to watch recession risk instead of relying on headlines. Building it meant choosing indicators, handling different release dates and missing data, testing the result against past recessions, and being honest about the limits.

## How it was tested

The methodology notes in [`methodology.md`](methodology.md) describe the backtest against NBER recession dates from 1967 on, including the false alarms. The notes also list the limits: the weights were fit on the same recessions they are checked against, the backtest uses revised data, and sudden shocks like 2020 show up late. The score is a dashboard, not a forecast probability.

## Files

| File | What it is |
|---|---|
| [`run.py`](run.py) | Weekly run: download data, compute the score, update history and latest output |
| [`insider.py`](insider.py) | Display-only insider-trading indicator from SEC Form 4 data sets |
| [`make_methodology.py`](make_methodology.py) | Builds the methodology notes from the model output |
| [`methodology.md`](methodology.md) | Data sources, method, weights, backtest, and limitations |
| [`model.json`](model.json) | Frozen weights and calibration |
| [`history.csv`](history.csv) | Weekly score history |
| [`latest.md`](latest.md), [`latest.json`](latest.json) | Latest weekly reading |
| `backtest_*.csv`, `backtest_*.json` | Backtest results |
| [`data/`](data/) | Cached copies of the downloaded public data |

## Skills shown

- Python data work with pandas and NumPy
- Pulling and cleaning public data from FRED, the OECD, and the SEC
- Indicator design, weighting, and backtesting against historical labels
- Documenting a model's limits honestly

## Run it

```bash
pip install pandas numpy matplotlib
python3 run.py --offline   # use the cached data in data/
python3 run.py             # download fresh data, then score
```

## Charts

The chart images are stored as base64 text with a `.b64` ending, because the GitHub upload tool accepts text only. To restore them:

```bash
python3 scripts/restore-binary-assets.py
```
