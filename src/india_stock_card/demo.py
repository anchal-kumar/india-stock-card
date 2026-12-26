"""Made-up companies, so that the tool can be tried and tested without any real data.

Every name and number is invented (a seeded random generator); any resemblance to a real company is chance.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

END = pd.Timestamp("2026-10-30")                 # last price date
FIRST_QUARTER = "2016-06-30"
SHOWN = ("SAMPLECO", "DEMOBANK", "SPLITOFF", "NEWCO")

# symbol: name, sector, first quarter, revenue Rs crore / quarter, growth / year, net margin, shares (crore, today), P/E
COMPANIES = {
    "SAMPLECO": ("Sample Consumer Ltd", "Fast Moving Consumer Goods", FIRST_QUARTER, 900, 0.12, 0.14, 40, 32),
    "PEERONE": ("Peer One Foods Ltd", "Fast Moving Consumer Goods", FIRST_QUARTER, 600, 0.09, 0.10, 25, 24),
    "PEERTWO": ("Peer Two Care Ltd", "Fast Moving Consumer Goods", FIRST_QUARTER, 1500, 0.07, 0.12, 60, 40),
    "PEERTHREE": ("Peer Three Beverages Ltd", "Fast Moving Consumer Goods", FIRST_QUARTER, 300, 0.15, 0.08, 10, 48),
    "DEMOBANK": ("Demo Bank Ltd", "Financial Services", FIRST_QUARTER, 4000, 0.14, 0.18, 200, 14),
    "SPLITOFF": ("Splitoff Industries Ltd", "Metals & Mining", FIRST_QUARTER, 2500, 0.05, 0.09, 80, 11),
    "NEWCO": ("Newco Technologies Ltd", "Information Technology", "2024-12-31", 250, 0.30, 0.11, 12, 55),
}
ACTIONS = {
    "SAMPLECO": [("2021-09-15", "Bonus 1:1"), ("2027-01-15", "Face Value Split - From Rs 2/- To Re 1/-")],   # the second is still ahead
    "SPLITOFF": [("2025-03-20", "Demerger")],
}


def _company(folder: Path, symbol: str, seed: int):
    name, sector, first, rev0, growth, margin, shares_cr, pe = COMPANIES[symbol]
    rng = np.random.default_rng(seed)
    lender = sector == "Financial Services"
    d = folder / symbol
    d.mkdir(parents=True)
    (d / "company.json").write_text(json.dumps({"name": name, "sector": sector}, indent=1) + "\n", encoding="utf-8")

    qe = pd.date_range(first, "2026-09-30", freq=pd.offsets.QuarterEnd())
    n = np.arange(len(qe))
    season = np.where(qe.month == 12, 1.08, np.where(qe.month == 6, 0.95, 1.0))
    revenue = rev0 * (1 + growth) ** (n / 4) * season * rng.normal(1, 0.02, len(n))
    core = revenue * margin / 0.75 * rng.normal(1, 0.05, len(n))           # profit before tax and exceptional items
    exceptional = np.zeros(len(n))
    if symbol == "SAMPLECO":
        exceptional[-4] = core[-4] * 1.9                                    # sale of a building, say
    pbt = core + exceptional
    profit = pbt * 0.75
    interest = revenue * (0.45 if lender else 0.01)

    actions = [(pd.Timestamp(t), s) for t, s in ACTIONS.get(symbol, [])]
    bonus = [t for t, s in actions if s.startswith("Bonus 1:1")]
    shares = np.array([shares_cr * 1e7 * (0.5 if any(q < t for t in bonus) else 1.0) for q in qe])
    published = qe + pd.to_timedelta(rng.integers(20, 29, len(n)), unit="D")
    for basis, k in (("standalone", 0.9), ("consolidated", 1.0)):
        eps = profit * k * 1e7 / shares
        pd.DataFrame({"quarter_end": qe.strftime("%Y-%m-%d"), "published": published.strftime("%Y-%m-%d"),
                      "revenue_cr": (revenue * k).round(2), "net_profit_cr": (profit * k).round(2),
                      "owners_net_profit_cr": (profit * k).round(2), "eps": eps.round(2), "pbt_cr": (pbt * k).round(2),
                      "core_pbt_cr": (core * k).round(2), "finance_cost_cr": (interest * k).round(2),
                      "shares": shares.astype(int)}).to_csv(d / f"results_{basis}.csv", index=False)

        half = [i for i, q in enumerate(qe) if q.month in (3, 9) and q >= pd.Timestamp("2024-09-30")]
        year_np = np.array([profit[max(0, i - 3):i + 1].sum() for i in half]) * k
        equity = year_np / (0.14 if lender else 0.20)
        bs = {"date": qe[half].strftime("%Y-%m-%d"), "format": "bank" if lender else "company",
              "equity_owners_cr": equity.round(1), "equity_total_cr": equity.round(1),
              "debt_cr": (equity * (1.2 if lender else 0.25)).round(1), "cash_cr": (equity * 0.15).round(1),
              "total_assets_cr": (equity * (9 if lender else 1.8)).round(1)}
        if not lender:
            bs.update(lt_debt_cr=(equity * 0.15).round(1), current_assets_cr=(equity * 0.8).round(1),
                      current_liabilities_cr=(equity * 0.45).round(1))
        pd.DataFrame(bs).to_csv(d / f"balance_{basis}.csv", index=False)
        span = [2 if qe[i].month == 9 else 4 for i in half]
        cash = np.array([profit[max(0, i + 1 - m):i + 1].sum() for i, m in zip(half, span)]) * k
        pd.DataFrame({"period_end": qe[half].strftime("%Y-%m-%d"), "months": [m * 3 for m in span],
                      "operating_cash_flow_cr": (cash * 1.1).round(1), "capex_cr": (cash * 0.35).round(1)}
                     ).to_csv(d / f"cashflow_{basis}.csv", index=False)

    # price = P/E (wandering around its usual level) x smoothed yearly EPS on today's share basis
    days = pd.bdate_range(max(pd.Timestamp("2017-01-02"), pd.Timestamp(first)), END)
    yearly = pd.Series(core * 0.75 * 4 * 1e7 / (shares_cr * 1e7), index=published).rolling(4, min_periods=1).mean()
    base = np.interp(days.asi8, yearly.index.asi8, yearly.to_numpy())
    wander = np.zeros(len(days))
    for i, e in enumerate(rng.normal(0, 0.012, len(days))):
        wander[i] = e + (0.995 * wander[i - 1] if i else 0)
    price = base * pe * np.exp(wander)
    for t in bonus:
        price[days < t] *= 2                                                # raw prices: not adjusted for the bonus
    pd.DataFrame({"date": days.strftime("%Y-%m-%d"), "close": price.round(2)}).to_csv(d / "prices.csv", index=False)

    rows = [(t, s) for t, s in actions]
    if symbol != "NEWCO":
        year_eps = pd.Series(profit * 1e7 / shares, index=qe)
        for y in range(2017, 2027):
            paid = year_eps[(year_eps.index > f"{y - 1}-03-31") & (year_eps.index <= f"{y}-03-31")].sum()
            rows.append((pd.Timestamp(f"{y}-07-15"), f"Dividend - Rs {paid * 0.35:.2f} Per Share"))
    pd.DataFrame(sorted(rows), columns=["ex_date", "subject"]).to_csv(d / "actions.csv", index=False, date_format="%Y-%m-%d")

    h = pd.date_range(max(pd.Timestamp("2023-06-30"), pd.Timestamp(first)), "2026-09-30", freq=pd.offsets.QuarterEnd())
    m = np.arange(len(h))
    own = pd.DataFrame({"date": h.strftime("%Y-%m-%d"), "promoter": (52 - 0.1 * m).round(2), "fii": (14 + 0.15 * m).round(2),
                        "dii": (16 + 0.05 * m).round(2), "mutual_funds": (9 + 0.05 * m).round(2)})
    own["other_public"] = (100 - own.promoter - own.fii - own.dii).round(2)
    own["pledged_pct_of_promoter_shares"] = 0.0
    own.to_csv(d / "shareholding.csv", index=False)


def write(folder) -> None:
    """Write every made-up company into `folder`."""
    for i, symbol in enumerate(COMPANIES):
        _company(Path(folder), symbol, seed=100 + i)
