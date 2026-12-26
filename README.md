# India Stock Card

A research card for any Indian listed company, built from your own CSV files and XBRL filings. It shows **facts and
comparisons**: no "fair value", no score that adds everything up, no buy or sell call. It works offline: it downloads
nothing and sends nothing.

[Quick start](#quick-start) · [Sample report](examples/SAMPLECO.md) · [Compare companies](examples/COMPARE.md) · [Data format](docs/DATA_FORMAT.md) · [MIT licence](LICENSE)

[![Picture of the sample card. P/E reported 19.8, without one-offs 29.4, own median 34.5, sector median 35.9. Net profit of 1,121 crore in December 2025 is marked as unusual.](examples/SAMPLECO.svg)](examples/SAMPLECO.md)

**Why the first number misleads.** This made-up company looks cheap at 19.8 times earnings. But one quarter earned
₹1,121 crore, against about ₹339 crore in the quarters around it. The card flags that quarter, and without the likely
one-off the P/E is about **29.4**. The tool draws this picture for every company with results.

## Quick start

With Python 3.10 or later, run these commands from the repository root.

```bash
python3 -m venv .venv
.venv/bin/pip install .
.venv/bin/stock-card demo
```

(On Windows: `.venv\Scripts\` instead of `.venv/bin/`.) The demo writes seven **made-up** companies to `demo-data/` and
the cards of four of them to `demo-cards/`: a report (`.md`), a picture (`.svg`) and all the numbers (`.json`) for each, plus a
[comparison](examples/COMPARE.md), also as [CSV](examples/COMPARE.csv).

## Inside the report

| Metric | Standalone | Consolidated |
|---|---|---|
| P/E now | 22.0 | 19.8 |
| P/E on normalised profit (one-offs removed, approx.) | 32.7 | 29.4 |
| P/E own-history median (months) | 38.4 (106 m) | 34.5 (106 m) |
| EPS growth the price assumes, at 12% required return | +10.3% | +8.8% |

- **Standalone and consolidated side by side**, because for a holding company they tell different stories.
- **Valuation against the company's own history** (percentile) and against sector peers.
- **Reverse DCF**: the growth today's price assumes, next to the growth actually delivered.
- **Graham, Buffett and Lynch checklists**, each rule with its number and a pass or fail.
- **"Read first" warnings**: one-off quarters, demergers, EPS filing errors, missing quarters, stale results.
- **Comparison table** for several companies, as Markdown and CSV.

## Use it on a real company

1. Make a folder `data/<SYMBOL>/` with `prices.csv` (columns `date,close`). That is the only file you must have.
2. Add `results_consolidated.csv` and `results_standalone.csv`, or import the results XBRL files (below).
3. Add splits, dividends, balance sheets and shareholding if you have them.
4. Build the card:

```bash
.venv/bin/stock-card card SYMBOL
.venv/bin/stock-card card SYMBOL1 SYMBOL2 SYMBOL3 --bond-yield 6.8
```

Every file and column is described in [docs/DATA_FORMAT.md](docs/DATA_FORMAT.md); `demo-data/` is a complete example.
Anything missing is shown as "—" or "not enough data", and a checklist rule without data is never counted as a fail.

**Results XBRL.** Listed companies file their quarterly results as XML. Give the tool such a file and it reads revenue, profit,
EPS, balance sheet and cash flow:

```bash
.venv/bin/stock-card import-xbrl SYMBOL results.xml --basis consolidated --published 2026-10-24
```

Some filings hold only 6- or 12-month totals. The tool works out the single quarter, and says so on the card.

**Peers.** Sector medians use the companies in your data folder with the same `sector` in `company.json`. At least three are needed.

## Where the data comes from

You supply it, and no market data is included here. Exchanges, brokers and data vendors each have terms of use. When this
was written (December 2026), the terms of NSE's website did not allow automated data collection, which is why there is no downloader.
Check the terms of the source you use, also before you publish cards built from it.

## How it calculates

- **Point in time.** A quarter counts only after the day it was published. Trailing twelve months (TTM) needs four consecutive quarters.
- **Share basis.** Prices, EPS and dividends are put on today's share basis with split and bonus factors. A split that is
  announced but not yet effective changes nothing.
- **EPS errors.** If one quarter's EPS does not fit its profit while the quarters on both sides agree, it is treated as a filing error,
  corrected, and listed under "Read first".
- **After a demerger**, percentiles are shown from one year after the event as well as over the full history.
- **Free cash flow** = operating cash flow − spending on property, plant, equipment, intangibles and investment property.

## Limits

- The reverse DCF treats earnings as cash paid to shareholders. That flatters companies that need a lot of capital.
- The investor checklists are simplified versions of published rules, not anyone's actual opinion.
- Filing-error and one-off detection are rules of thumb. They can miss a case or flag a genuine one.
- A card is only as good as the files behind it. Check important numbers against the company's own filing.

## Tests

```bash
.venv/bin/pip install -e ".[test]"
.venv/bin/python -m pytest
```

## About

Research and education only, **not investment advice**. Not affiliated with NSE, BSE or any company or investor named here.

Licence: [MIT](LICENSE).
