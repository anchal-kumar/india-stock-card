# Data files

One folder per company: `data/<SYMBOL>/`. Run `stock-card demo` and open `demo-data/SAMPLECO/` to see all of them filled in.

**Rules for every file:** plain CSV with a header row; dates as `2026-03-31`; numbers without commas or currency signs;
leave a cell empty when you don't have the value. 1 crore = 10 million.

`<basis>` is `standalone` or `consolidated`. Either one is enough.

## prices.csv (required)

| Column | Meaning |
|---|---|
| `date` | Trading day |
| `close` | Closing price **as traded, not adjusted** for splits or bonuses |

If your prices are already adjusted, leave splits and bonuses out of `actions.csv` and give every EPS and dividend on today's
share basis too. The card's date is the last date in this file. Percentiles need at least two years of prices.

## actions.csv

| Column | Meaning |
|---|---|
| `ex_date` | Ex-date |
| `subject` | The announcement, for example `Bonus 1:1`, `Dividend - Rs 5 Per Share`, `Demerger` |
| `factor` | Optional. Price multiplier of a split or bonus (`0.5` for a 1:1 bonus) |
| `dividend_ps` | Optional. Dividend in Rs per share |

`factor` and `dividend_ps` are read from the text when left empty. Leaving out a split or bonus makes the P/E wrong.
The card warns when a text looks like a split or bonus but its ratio cannot be read; then fill in `factor`.

Without this file the card says that dividends are unknown. For a company that has never paid one, make the file with only its header row.

## results_&lt;basis&gt;.csv

One row per quarter, as **originally** published.

| Column | Meaning |
|---|---|
| `quarter_end` | Last day of the quarter (required) |
| `published` | Day the results came out (required) |
| `revenue_cr`, `net_profit_cr`, `eps` | Rs crore, Rs crore, basic EPS in Rs |
| `pbt_cr` | Profit before tax |
| `core_pbt_cr` | Profit before exceptional items and tax; needed to spot one-off quarters |
| `finance_cost_cr` | Interest; needed for interest cover and ROCE |
| `owners_net_profit_cr` | Consolidated only: profit of the parent's owners, without minority interests |
| `shares` | Number of shares at that time; worked out from profit ÷ EPS when empty |
| `full_year_eps` | March quarter only: EPS of the full year, used to repair a wrong quarterly EPS |
| `months` | `6`, `9` or `12` if the row holds a cumulative figure; empty means one quarter |
| `accounting_basis` | Any label. Change it when the company moves to an accounting format that cannot be compared with the old one (some insurers did) |

## balance_&lt;basis&gt;.csv

Rs crore: `date`, `equity_owners_cr` (both required), `format` (`company`, `bank` or `lender`; empty means `company`), `equity_total_cr`,
`debt_cr`, `cash_cr`, `lt_debt_cr`, `current_assets_cr`, `current_liabilities_cr`, `total_assets_cr`.

## cashflow_&lt;basis&gt;.csv

Rs crore, since the start of the financial year: `period_end`, `months` (`6` or `12`), `operating_cash_flow_cr` (all required), `capex_cr`.

## shareholding.csv

Percent, one row per quarter: `date` (required), `promoter`, `fii`, `dii`, `mutual_funds`, `other_public`, `pledged_pct_of_promoter_shares`.

## company.json

```json
{"name": "Sample Consumer Ltd", "sector": "Fast Moving Consumer Goods"}
```

`sector` groups peers, so spell it the same way for each. Two uses are built in: `Financial Services` hides interest cover, and `Metals & Mining`,
`Oil Gas & Consumable Fuels`, `Construction Materials`, `Chemicals`, `Basic Materials` and `Energy` are marked as cyclical.

## filings/

Written by `stock-card import-xbrl`. For the same quarter, an imported filing is used instead of the CSV row.
