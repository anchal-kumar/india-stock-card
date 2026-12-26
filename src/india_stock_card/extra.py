"""Extra metrics for the card: price levels, reference values and ownership.

card["extra"] = {
  "price":     200-day average, 3-year median close
  "bases":     per basis: operating margin (now and a year ago), price at own median P/E, P/S and P/B,
               DCF value if EPS keeps growing at its delivered 5-year rate
  "ownership": promoter / FII / DII / other public % (latest and change), promoter pledge
}
Every number is named for what it is; there is no composite score and no verdict.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import analysis as A
from .store import Store

DCF_RATE = 0.12          # same required return as the reverse-DCF column shown in the summary
DCF_GROWTH_CAP = 0.20    # delivered growth above this is capped (a 10-year compounding assumption)


def price_extras(D: Store, symbol: str) -> dict:
    px = D.prices(symbol)
    if px.empty:
        return {}
    last = px.index[-1]
    p3 = px[px.index > last - pd.DateOffset(years=3)]
    return {"sma200": float(px.tail(200).mean()) if len(px) >= 200 else None,
            "median_close_3y": float(p3.median()) if len(p3) >= 500 else None}


def _price_on(px: pd.Series, d) -> float | None:
    x = px[px.index <= pd.Timestamp(d)]
    return float(x.iloc[-1]) if len(x) else None


def basis_extras(D: Store, symbol: str, basis: str, f: dict, price: float, asof: str) -> dict:
    out = {}
    q = A._prep(D, symbol, basis)
    if not q.empty:
        def op_margin(at):
            pbt, fin, rev = (A.ttm_asof(q, c, at) for c in ("pbt_lakh", "finance_cost_lakh", "revenue_lakh"))
            return (pbt + fin) / rev if None not in (pbt, fin, rev) and rev > 0 else None
        out["op_margin_ttm"] = op_margin(asof)
        out["op_margin_ttm_1y_ago"] = op_margin(pd.Timestamp(asof) - pd.DateOffset(years=1))
    eps = f.get("ttm_eps")
    pe_med = (f.get("pe_history") or {}).get("median")
    out["price_at_median_pe"] = eps * pe_med if eps and eps > 0 and pe_med else None
    ps, ps_med = f.get("ps"), (f.get("ps_history") or {}).get("median")
    out["price_at_median_ps"] = price * ps_med / ps if ps and ps_med else None
    # P/B history: only the balance-sheet dates in the data
    bal = f.get("balance") or {}
    out["pb_dates"] = 0
    mcap = bal.get("market_cap_cr")
    if mcap and bal.get("bvps"):
        shares = mcap * 1e7 / price                       # today's share basis = basis of adjusted prices
        bs = D.balance_sheets(symbol, basis)
        px = D.prices(symbol)
        pbs = []
        for r in (bs.itertuples() if not bs.empty else []):
            p = _price_on(px, r.date)
            if p and r.equity_owners_cr and r.equity_owners_cr > 0:
                pbs.append(p / (r.equity_owners_cr * 1e7 / shares))
        if pbs:
            out["pb_dates"] = len(pbs)
            out["median_pb"] = float(np.median(pbs))
            out["price_at_median_pb"] = bal["bvps"] * float(np.median(pbs))
    g = f.get("eps_cagr_5y")
    if eps and eps > 0 and g is not None:
        gg = min(g, DCF_GROWTH_CAP)
        out["dcf_growth_used"] = gg
        out["dcf_value_at_delivered_growth"] = A.value_from_growth(eps, gg, DCF_RATE)
    return out


def ownership(D: Store, symbol: str) -> dict:
    """Promoter / FII / DII % (latest, and change against about 1 and 3 years earlier) and promoter pledge."""
    h = D.shareholding(symbol)
    if h.empty:
        return {"error": "no shareholding file"}
    val = lambda row, k: None if row is None or pd.isna(row[k]) else float(row[k])
    last = h.iloc[-1]

    def before(**offset):
        x = h[h.date <= last.date - pd.DateOffset(**offset)]
        return x.iloc[-1] if len(x) else None

    y1, y3 = before(months=11), before(years=3)
    chg = lambda k, row: val(last, k) - val(row, k) if val(last, k) is not None and val(row, k) is not None else None
    day = lambda row: None if row is None else str(row.date.date())
    return {"as_of": day(last), **{k: val(last, k) for k in ("promoter", "fii", "dii", "mutual_funds", "other_public")},
            "compare_1y": day(y1), "promoter_chg_1y": chg("promoter", y1), "fii_chg_1y": chg("fii", y1), "dii_chg_1y": chg("dii", y1),
            "compare_3y": day(y3), "promoter_chg_3y": chg("promoter", y3),
            "pledged_pct_of_promoter_shares": val(last, "pledged_pct_of_promoter_shares")}


def extras(D: Store, card: dict) -> dict:
    sym, price, asof = card["symbol"], card["price"]["price"], card["asof"]
    return {"price": price_extras(D, sym), "ownership": ownership(D, sym),
            "bases": {b: basis_extras(D, sym, b, f, price, asof) for b, f in card["bases"].items() if f}}
