"""Analysis for the stock card. Every company figure is computed for BOTH bases
(standalone and consolidated) side by side. Nothing here outputs a "fair value" or a buy/sell verdict:

  facts        TTM revenue / net profit / EPS, growth, FY history, consistency, margins
  valuation    P/E, P/S, dividend yield now vs the stock's OWN history (percentile) and vs sector peers
  reverse DCF  the EPS growth the current price implies, compared with growth actually delivered
  dividends    TTM and FY dividends, payout ratio, cuts, streak
  risk flags   holding-company standalone, demergers, losses, stale or missing data

All history is point-in-time: a quarter counts only from the day its results were published.
"""
from __future__ import annotations

import sys

import numpy as np
import pandas as pd

from .store import BASES, DataError, Store, quarter_index

R_LIST = (0.11, 0.12, 0.13)     # discount rates shown in the reverse DCF
G_TERMINAL = 0.05               # long-run growth after year 10 (nominal, India)
YEARS = 10
BOND_YIELD = 0.065              # India 10-year government bond yield (an assumption: pass the current one)
# "Metals & Mining" etc. are the exchange's industry names, "Basic Materials" / "Energy" the international ones
CYCLICAL = ("Basic Materials", "Energy", "Metals & Mining", "Oil Gas & Consumable Fuels", "Construction Materials", "Chemicals")


def _known(x):
    """None for a value that is missing in the data (NaN), so that it is never shown or scored as a number."""
    if isinstance(x, dict):
        return {k: _known(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_known(v) for v in x]
    return None if isinstance(x, (float, np.floating)) and np.isnan(x) else x


# ── generic helpers (unit-tested) ────────────────────────────────────────────

def percentile_rank(history: pd.Series, value: float) -> float | None:
    """Share of history (%) at or below `value`. 10 means 'cheaper than 90% of its own history' for P/E."""
    h = pd.Series(history).dropna()
    if len(h) < 12 or value is None or not np.isfinite(value):
        return None
    return round(float((h <= value).mean() * 100), 0)


def cagr(first: float, last: float, years: float) -> float | None:
    if first is None or last is None or years <= 0 or not (first > 0 and last > 0):
        return None
    return (last / first) ** (1 / years) - 1


def value_from_growth(eps: float, g: float, r: float, g_term: float = G_TERMINAL, years: int = YEARS) -> float:
    """Present value per share of earnings growing at g for `years`, then g_term forever, discounted at r.
    Treats earnings as cash available to shareholders (an optimistic proxy for capital-hungry firms)."""
    pv, e = 0.0, eps
    for t in range(1, years + 1):
        e *= 1 + g
        pv += e / (1 + r) ** t
    return pv + e * (1 + g_term) / (r - g_term) / (1 + r) ** years


def implied_growth(price: float, eps: float, r: float, lo=-0.5, hi=0.8) -> float | None:
    """EPS growth (10 yrs) the price implies at discount rate r (bisection). None if EPS <= 0."""
    if eps is None or eps <= 0 or price is None or price <= 0:
        return None
    f = lambda g: value_from_growth(eps, g, r) - price
    if f(lo) > 0:
        return lo
    if f(hi) < 0:
        return hi
    for _ in range(80):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if f(mid) < 0 else (lo, mid)
    return (lo + hi) / 2


def ttm_asof(q: pd.DataFrame, col: str, asof) -> float | None:
    """Sum of the latest 4 CONSECUTIVE quarters published strictly before `asof` (None if a gap)."""
    x = q[(q.published < pd.Timestamp(asof)) & q[col].notna()]
    if len(x) < 4:
        return None
    last = x.q.max()
    four = x[x.q.isin(range(last - 3, last + 1))]
    return float(four[col].sum()) if len(four) == 4 else None


# ── per-basis analysis ───────────────────────────────────────────────────────

def _prep(D: Store, symbol: str, basis: str) -> pd.DataFrame:
    q = D.quarters(symbol, basis)
    if q.empty:
        return q
    q = q.copy()                                 # the store's table is shared
    f = np.array([D.split_factor_after(symbol, p) for p in q.published])
    q["eps_adj"] = q.eps_basic * f
    q["revps_adj"] = q.revenue_lakh * 1e5 / q.shares * f
    q["fy"] = np.where(q.quarter_end.dt.month >= 4, q.quarter_end.dt.year + 1, q.quarter_end.dt.year)
    return q


def _fy_table(q: pd.DataFrame) -> pd.DataFrame:
    g = q.groupby("fy")
    t = pd.DataFrame({"n": g.size(), "revenue_cr": g.revenue_lakh.sum(min_count=4) / 100,
                      "np_cr": g.net_profit_lakh.sum(min_count=4) / 100, "eps": g.eps_adj.sum(min_count=4)})
    return t[t.n == 4].drop(columns="n").dropna()


def _fix_eps_outliers(q: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Some filings carry a wrong EPS for one quarter. Signature: EPS ÷ profit jumps for ONE quarter while the quarters on both
    sides agree with each other (a split/bonus or share issue moves the ratio permanently, not for one quarter; share
    counts parsed from paid-up capital are not used because some filings state capital in the wrong unit). Checked on
    total profit AND owners' profit, because minority interests legitimately move EPS; tiny profits skipped.
    Correction: the Q4 filing's full-year EPS − Q1..Q3 when available, else the neighbours' EPS ÷ profit × profit."""
    q = q.copy().reset_index(drop=True)
    notes = []

    def ratio(profit):
        r = (q.eps_basic / profit).where((profit.abs() > 0) & (q.eps_basic.abs() > 0.05))
        return r.where(r > 0)

    r_np = ratio(q.net_profit_lakh)
    r_own = ratio(q["owners_np_lakh"]) if "owners_np_lakh" in q else r_np
    absnp = q.net_profit_lakh.abs()
    for i in range(max(1, len(q) - 8), len(q)):
        nb = [k for k in (i - 1, i + 1) if 0 <= k < len(q)]
        if len(nb) < 2:
            nb = [k for k in (i - 2, i - 1) if k >= 0]          # latest quarter: the two before it must agree
        if len(nb) < 2 or q.at[i, "quarter_end"] - q.at[nb[0], "quarter_end"] > pd.Timedelta(days=200):
            continue
        a, b = r_np[nb[0]], r_np[nb[1]]
        if pd.isna(r_np[i]) or pd.isna(a) or pd.isna(b) or abs(a / b - 1) > 0.10:
            continue
        if absnp[i] < 0.2 * absnp[nb].median():
            continue
        m = (a + b) / 2
        if abs(r_np[i] / m - 1) <= 0.25:
            continue
        oa, ob = r_own[nb[0]], r_own[nb[1]]
        if pd.notna(r_own[i]) and pd.notna(oa) and pd.notna(ob) and abs(r_own[i] / ((oa + ob) / 2) - 1) <= 0.25:
            continue                                              # consistent with owners' profit: genuine
        qe = q.at[i, "quarter_end"]
        # which figure is the odd one? compare each with its own neighbours
        e_nb, p_nb = q.eps_basic[nb].abs().mean(), absnp[nb].mean()
        odd_eps = abs(np.log(abs(q.at[i, "eps_basic"]) / e_nb)) if e_nb > 0 else 0
        odd_np = abs(np.log(absnp[i] / p_nb)) if p_nb > 0 and absnp[i] > 0 else 0
        if odd_np > odd_eps:
            notes.append(f"{qe.date()}: the PROFIT filed (₹{q.at[i, 'net_profit_lakh'] / 100:,.0f} Cr) does not match the EPS filed "
                         f"(₹{q.at[i, 'eps_basic']:.2f}, in line with nearby quarters); profit-based figures that include this "
                         "quarter (TTM profit, margins, ROE) may be wrong; EPS kept as filed")
            continue
        new, how = m * q.at[i, "net_profit_lakh"], "neighbouring quarters' EPS ÷ profit"
        prev3 = q[(q.quarter_end < qe) & (q.quarter_end > qe - pd.DateOffset(months=11))]
        fy = q.at[i, "fy_eps_filed"] if "fy_eps_filed" in q else np.nan
        if qe.month == 3 and pd.notna(fy) and len(prev3) == 3 and prev3.eps_basic.notna().all():
            cand = fy - prev3.eps_basic.sum()
            if new and abs(cand / new - 1) < 0.25:                 # the two estimates agree -> use the filed one
                new, how = cand, "the filing's own full-year EPS − Q1–Q3"
        notes.append(f"{qe.date()}: EPS filed ₹{q.at[i, 'eps_basic']:.2f} does not match the profit filed; "
                     f"₹{new:.2f} used (from {how}; filing error)")
        q.at[i, "eps_adj"] = q.at[i, "eps_adj"] * new / q.at[i, "eps_basic"]
    return q, notes


def basis_facts(D: Store, symbol: str, basis: str, price: float, asof) -> dict | None:
    q = _prep(D, symbol, basis)
    if q.empty or q.revenue_lakh.notna().sum() == 0:
        return None
    q, eps_notes = _fix_eps_outliers(q)
    live = q[q.published < pd.Timestamp(asof)]
    if live.empty:
        return None
    last = live.iloc[-1]
    ttm_rev, ttm_np, ttm_eps = (ttm_asof(q, c, asof) for c in ("revenue_lakh", "net_profit_lakh", "eps_adj"))
    yago = pd.Timestamp(asof) - pd.DateOffset(years=1)
    p_rev, p_np, p_eps = (ttm_asof(q, c, yago) for c in ("revenue_lakh", "net_profit_lakh", "eps_adj"))
    fy = _fy_table(live)
    last_fy = fy.index.max() if len(fy) else None

    def fy_cagr(col, n):
        if last_fy is None or (last_fy - n) not in fy.index:
            return None
        return cagr(fy.loc[last_fy - n, col], fy.loc[last_fy, col], n)

    recent = live[live.q > live.q.max() - 20]                       # last 5 years of quarters
    yoy = recent.set_index("q").net_profit_lakh
    prev = live.set_index("q").net_profit_lakh
    np_up = sum(1 for k, v in yoy.items() if (k - 4) in prev.index and pd.notna(v) and pd.notna(prev[k - 4]) and v > prev[k - 4])
    np_cmp = sum(1 for k, v in yoy.items() if (k - 4) in prev.index and pd.notna(v) and pd.notna(prev[k - 4]))
    core_ttm, core_prev = ttm_asof(q, "core_pbt_lakh", asof), ttm_asof(q, "core_pbt_lakh", yago)
    oneoffs = []
    npq = live.set_index("q").net_profit_lakh
    cpq = live.set_index("q").core_pbt_lakh
    for k in list(npq.index)[-8:]:
        near = [i for i in npq.index if 0 < abs(i - k) <= 2]
        ref = npq[near].dropna()
        v = npq[k]
        if len(ref) >= 3 and pd.notna(v) and ref.median() > 0 and (v > 2 * ref.median() or v < 0.4 * ref.median()):
            # a one-off sits BELOW the operating line: if profit before exceptional items moved the same way, it is
            # an operating swing (seasonality, a strong quarter), not a one-off
            cref, c = cpq[near].dropna(), cpq[k]
            if v > 0 and pd.notna(c) and c > 0 and len(cref) >= 3 and cref.median() > 0 and \
                    abs(np.log(v / ref.median()) - np.log(c / cref.median())) < np.log(1.5):
                continue
            qe = live.loc[live.q == k, "quarter_end"].iloc[0].date()
            oneoffs.append(f"{qe}: net profit ₹{v/100:,.0f} Cr vs ₹{ref.median()/100:,.0f} Cr typical nearby")
    fin_ttm = ttm_asof(q, "finance_cost_lakh", asof)
    pbt_ttm = ttm_asof(q, "pbt_lakh", asof)
    margins = (recent.net_profit_lakh / recent.revenue_lakh).replace([np.inf, -np.inf], np.nan)
    pe = price / ttm_eps if ttm_eps and ttm_eps > 0 else None
    # Normalised P/E: TTM profit before exceptional items & tax x the company's usual conversion to net
    # profit (median NP / core PBT of its last 12 quarters). Catches exceptional items AND one-off gains
    # booked below PBT (e.g. discontinued operations on a demerger). Shown when it differs > 10%.
    pe_core, norm_ratio = None, None
    conv = (live.net_profit_lakh / live.core_pbt_lakh).where(live.core_pbt_lakh > 0).tail(12)
    conv = conv[(conv > 0) & (conv < 1.5)]
    if ttm_eps and ttm_np and core_ttm and core_ttm > 0 and ttm_np > 0 and len(conv) >= 6:
        norm_ratio = core_ttm * float(conv.median()) / ttm_np
        if abs(norm_ratio - 1) > 0.10 and ttm_eps * norm_ratio > 0:
            pe_core = price / (ttm_eps * norm_ratio)
    ps = price / (ttm_asof(q, "revps_adj", asof) or np.nan)
    gaps = int(live.q.max() - live.q.min() + 1 - live.q.nunique())
    return {
        "basis": basis,
        "latest_quarter": str(last.quarter_end.date()), "latest_published": str(last.published.date()),
        "ttm_revenue_cr": None if ttm_rev is None else ttm_rev / 100,
        "ttm_np_cr": None if ttm_np is None else ttm_np / 100,
        "ttm_eps": ttm_eps,
        "ttm_revenue_growth": (ttm_rev / p_rev - 1) if ttm_rev and p_rev and p_rev > 0 else None,
        "ttm_np_growth": (ttm_np / p_np - 1) if ttm_np and p_np and p_np > 0 else None,
        "ttm_eps_growth": (ttm_eps / p_eps - 1) if ttm_eps and p_eps and p_eps > 0 else None,
        "ttm_core_pbt_cr": None if core_ttm is None else core_ttm / 100,
        "ttm_core_pbt_growth": (core_ttm / core_prev - 1) if core_ttm and core_prev and core_prev > 0 else None,
        "unusual_quarters": oneoffs,
        "eps_corrections": eps_notes,
        "quarters_of_data": int(live.q.nunique()),
        "last_fy": int(last_fy) if last_fy else None,
        "rev_cagr_3y": fy_cagr("revenue_cr", 3), "rev_cagr_5y": fy_cagr("revenue_cr", 5),
        "np_cagr_3y": fy_cagr("np_cr", 3), "np_cagr_5y": fy_cagr("np_cr", 5),
        "eps_cagr_3y": fy_cagr("eps", 3), "eps_cagr_5y": fy_cagr("eps", 5),
        "loss_quarters_5y": int((recent.net_profit_lakh < 0).sum()), "quarters_5y": int(len(recent)),
        "np_up_yoy_quarters_5y": f"{np_up}/{np_cmp}",
        "np_margin_ttm": (ttm_np / ttm_rev) if ttm_np is not None and ttm_rev else None,
        "np_margin_median_5y": float(margins.median()) if margins.notna().any() else None,
        "interest_cover_ttm": ((pbt_ttm + fin_ttm) / fin_ttm) if fin_ttm and fin_ttm > 0 and pbt_ttm is not None else None,
        "pe": pe, "ps": ps if np.isfinite(ps) else None,
        "pe_normalised": pe_core, "normalised_eps_ratio": norm_ratio,
        "earnings_yield": (1 / pe) if pe else None,
        "missing_quarters_in_history": gaps,
        "other_accounting_quarters": int(live.other_accounting.sum()),
        "derived_quarters": [f"{r.quarter_end.date()}: {r.period_note}" for r in live.tail(12).itertuples()
                             if isinstance(r.period_note, str) and r.period_note],
        "fy_table": fy.tail(6).round(2).reset_index().to_dict("records"),
        "fy_table_all": fy.tail(10).round(4).reset_index().to_dict("records"),
        "quarters_table": live.tail(8)[["quarter_end", "published", "revenue_lakh", "net_profit_lakh", "eps_basic"]]
            .assign(quarter_end=lambda x: x.quarter_end.dt.date.astype(str), published=lambda x: x.published.dt.date.astype(str),
                    revenue_cr=lambda x: (x.revenue_lakh / 100).round(1), np_cr=lambda x: (x.net_profit_lakh / 100).round(1))
            [["quarter_end", "published", "revenue_cr", "np_cr", "eps_basic"]].to_dict("records"),
        "_q": q,
    }


def history(symbol: str, basis_q: pd.DataFrame | None, px: pd.Series, divs: pd.DataFrame, start=None) -> pd.DataFrame:
    """Month-end P/E, P/S (per basis) and dividend yield, point-in-time."""
    me = px.groupby(px.index.to_period("M")).tail(1)
    me = me[me.index >= px.index[0] + pd.DateOffset(years=1)]
    if start is not None:
        me = me[me.index >= start]
    rows = []
    for t, p in me.items():
        r = {"date": t, "price": p}
        if basis_q is not None and not basis_q.empty:
            eps = ttm_asof(basis_q, "eps_adj", t + pd.Timedelta(days=1))
            rps = ttm_asof(basis_q, "revps_adj", t + pd.Timedelta(days=1))
            r["pe"] = p / eps if eps and eps > 0 else np.nan
            r["ps"] = p / rps if rps and rps > 0 else np.nan
        dps = divs[(divs.ex_date > t - pd.Timedelta(days=365)) & (divs.ex_date <= t)].dps_adj.sum()
        r["dy"] = dps / p
        rows.append(r)
    return pd.DataFrame(rows).set_index("date") if rows else pd.DataFrame()


def dividend_facts(symbol: str, divs: pd.DataFrame, price: float, asof, eps_fy: dict) -> dict:
    t = pd.Timestamp(asof)
    ttm = divs[(divs.ex_date > t - pd.Timedelta(days=365)) & (divs.ex_date <= t)].dps_adj.sum()
    d = divs.copy()
    d["fy"] = np.where(d.ex_date.dt.month >= 4, d.ex_date.dt.year + 1, d.ex_date.dt.year)
    cur_fy = t.year + 1 if t.month >= 4 else t.year
    fy = d.groupby("fy").dps_adj.sum()
    full = fy[fy.index < cur_fy]
    years = list(range(cur_fy - 6, cur_fy))
    fy_list = {int(y): round(float(fy.get(y, 0.0)), 2) for y in years}
    cuts = sum(1 for a, b in zip(years[:-1], years[1:]) if fy_list[a] > 0 and fy_list[b] < 0.9 * fy_list[a])
    streak = 0
    for y in reversed(years):
        if fy_list[y] > 0:
            streak += 1
        else:
            break
    payout = {}
    for b, e in eps_fy.items():                        # FY dividends (by ex-date) / FY EPS, per basis
        vals = [fy_list[y] / e[y] for y in years if y in e and e[y] and e[y] > 0 and fy_list[y] > 0]
        payout[b] = float(np.median(vals[-3:])) if vals else None
    return {"ttm_dps": float(ttm), "yield": ttm / price if price else None, "fy_dps": fy_list,
            "fy_in_progress": {int(cur_fy): round(float(fy.get(cur_fy, 0.0)), 2)},
            "cuts_last_5y": cuts, "years_paid_streak": streak, "payout_median_3y": payout,
            "last_dividends": divs.tail(6)[["ex_date", "subject", "dividend_ps"]]
                .assign(ex_date=lambda x: x.ex_date.dt.date.astype(str)).to_dict("records")}


def price_facts(px: pd.Series, divs: pd.DataFrame) -> dict:
    p, t = px.iloc[-1], px.index[-1]
    out = {"price": float(p), "price_date": str(t.date()),
           "high_52w": float(px[px.index > t - pd.Timedelta(days=365)].max()),
           "low_52w": float(px[px.index > t - pd.Timedelta(days=365)].min())}
    for yrs in (1, 3, 5):
        start = t - pd.DateOffset(years=yrs)
        h = px[px.index <= start]
        if len(h):
            d = divs[(divs.ex_date > start) & (divs.ex_date <= t)].dps_adj.sum()
            out[f"price_cagr_{yrs}y"] = (p / h.iloc[-1]) ** (1 / yrs) - 1
            out[f"total_return_cagr_{yrs}y"] = ((p + d) / h.iloc[-1]) ** (1 / yrs) - 1
    return out


def _hist_stats(h: pd.Series, now: float | None) -> dict:
    h = h.dropna()
    if now is None or len(h) < 12:
        return {"now": now, "median": float(h.median()) if len(h) else None, "pct": None, "months": int(len(h))}
    return {"now": now, "median": float(h.median()), "min": float(h.min()), "max": float(h.max()),
            "pct": percentile_rank(h, now), "months": int(len(h))}


# ── peers ────────────────────────────────────────────────────────────────────

def peer_snapshot(D: Store, symbol: str, asof) -> dict:
    """Medians over the companies in the data folder that share this company's sector (at least 3 needed)."""
    sec = D.sector(symbol)
    if not sec:
        return {"sector": None}
    rows = []
    for s in D.symbols():
        try:
            if D.sector(s) != sec or all(D.quarters(s, b).empty for b in BASES):
                continue
            px = D.prices(s)
        except DataError as e:
            if s == symbol:
                raise
            print(f"peer {s} skipped: {e}", file=sys.stderr)
            continue
        px = px[px.index <= pd.Timestamp(asof)]
        if px.empty:
            continue
        p = px.iloc[-1]
        r = {"symbol": s}
        for b in BASES:
            q = _prep(D, s, b)
            if q.empty:
                continue
            q = _fix_eps_outliers(q)[0]
            eps = ttm_asof(q, "eps_adj", asof + pd.Timedelta(days=1))
            rps = ttm_asof(q, "revps_adj", asof + pd.Timedelta(days=1))
            r[f"pe_{b}"] = p / eps if eps and eps > 0 else np.nan
            r[f"ps_{b}"] = p / rps if rps and rps > 0 else np.nan
            bf = balance_facts(D, s, b, p, q, []) or {}
            r[f"pb_{b}"] = bf.get("pb") if bf.get("pb") else np.nan
            r[f"roe_{b}"] = bf.get("roe") if bf.get("roe") is not None else np.nan
            company = bf.get("format") == "company"
            r[f"roce_{b}"] = bf.get("roce") if company and bf.get("roce") is not None else np.nan
            r[f"roa_{b}"] = bf.get("roa") if not company and bf.get("roa") is not None else np.nan   # lenders only
        dv = D.dividends(s)
        r["dy"] = dv[(dv.ex_date > asof - pd.Timedelta(days=365)) & (dv.ex_date <= asof)].dps_adj.sum() / p
        rows.append(r)
    if not rows:
        return {"sector": sec, "n_peers": 0}
    P = pd.DataFrame(rows).set_index("symbol")
    out = {"sector": sec, "n_peers": int(len(P))}
    for c in P.columns:
        col = P[c].replace([np.inf, -np.inf], np.nan).dropna()
        if c.startswith(("pe", "pb")):
            col = col[col > 0]
        if len(col) >= 3:
            out[f"{c}_median"] = float(col.median())
            if symbol in col.index:
                out[f"{c}_rank"] = f"{int((col <= col[symbol]).sum())}/{len(col)}"
    return out


# ── the card ─────────────────────────────────────────────────────────────────

def build_card(D: Store, symbol: str, peers: bool = True, bond_yield: float = BOND_YIELD) -> dict:
    symbol = symbol.upper()
    px = D.prices(symbol)
    asof = px.index[-1]
    price = float(px.iloc[-1])
    divs = D.dividends(symbol)
    ev_date, ev_subj = D.last_structural_event(symbol)
    card = {"symbol": symbol, "name": D.company(symbol).get("name"), "sector": D.sector(symbol), "asof": str(asof.date()),
            "price": price_facts(px, divs), "events": D.corporate_events(symbol)
            .assign(ex_date=lambda x: x.ex_date.dt.date.astype(str)).to_dict("records"),
            "structural_event": None if ev_date is None else {"date": str(ev_date.date()), "subject": ev_subj},
            "bases": {}, "flags": []}
    hist_start = None
    if ev_date is not None:
        hist_start = ev_date + pd.DateOffset(years=1)       # TTM needs 4 clean quarters after the event
        if hist_start <= asof:
            card["flags"].append(f"{ev_subj} on {ev_date.date()}: own-history percentiles are shown both since "
                                 f"{hist_start.date()} (like-for-like) and over the full history (includes the pre-event company).")
        else:
            card["flags"].append(f"{ev_subj} on {ev_date.date()}: like-for-like history is not available until "
                                 f"{hist_start.date()}; only full-history percentiles (pre-event company included) are shown.")
        if ev_date > asof - pd.DateOffset(months=15):
            card["flags"].append(f"{ev_subj} on {ev_date.date()}: TTM earnings still include quarters from before "
                                 "the event, and older price history describes a different company. Valuation "
                                 "multiples, history percentiles, ROE/ROCE (post-event equity vs pre-event profit) "
                                 "and the investor checks are NOT comparable yet.")
    odd = D.splits_without_factor(symbol)
    for r in odd.itertuples():
        card["flags"].append(f"'{r.subject}' on {r.ex_date.date()} looks like a split or bonus, but its ratio could not be read: prices, EPS "
                             "and P/E are NOT adjusted for it. Fill in the factor column of actions.csv (1 = no effect).")
    if not D.has_actions(symbol):
        card["flags"].append("No actions.csv: dividends are unknown, and nothing is adjusted for splits or bonuses.")
    eps_fy = {}
    for b in BASES:
        f = basis_facts(D, symbol, b, price, asof)
        if f is None:
            card["bases"][b] = None
            continue
        q = f.pop("_q")
        hf = history(symbol, q, px, divs)
        h = hf[hf.index >= hist_start] if hist_start is not None and len(hf) else hf
        col = lambda x, k: x[k] if k in x else pd.Series(dtype=float)
        f["pe_history"] = _hist_stats(col(h, "pe"), f["pe"])
        f["ps_history"] = _hist_stats(col(h, "ps"), f["ps"])
        if hist_start is not None:
            f["pe_history_full"] = _hist_stats(col(hf, "pe"), f["pe"])
            f["ps_history_full"] = _hist_stats(col(hf, "ps"), f["ps"])
        f["reverse_dcf"] = {f"{int(r*100)}%": implied_growth(price, f["ttm_eps"], r) for r in R_LIST}
        eps_fy[b] = {r["fy"]: r["eps"] for r in f["fy_table"]}
        f["balance"] = balance_facts(D, symbol, b, price, q, f["fy_table_all"])
        card["bases"][b] = f
    hd = history(symbol, None, px, divs)
    card["dividends"] = dividend_facts(symbol, divs, price, asof, eps_fy)
    dy = hd["dy"] if "dy" in hd else pd.Series(dtype=float)
    card["dividends"]["yield_history"] = _hist_stats(dy[dy.index >= hist_start] if hist_start is not None else dy, card["dividends"]["yield"])
    if hist_start is not None:
        card["dividends"]["yield_history_full"] = _hist_stats(dy, card["dividends"]["yield"])
    if not D.has_actions(symbol):                       # unknown is not the same as "never paid"
        card["dividends"] = {"available": False}
        for y in (1, 3, 5):
            card["price"].pop(f"total_return_cagr_{y}y", None)
    missing_amt = D.dividends_without_amount(symbol)
    if len(missing_amt):
        card["flags"].append(f"{len(missing_amt)} dividend announcement(s) have no amount "
                             f"({', '.join(missing_amt.ex_date.dt.date.astype(str))}): dividend totals may be understated.")
    s, c = card["bases"].get("standalone"), card["bases"].get("consolidated")
    if c is None:
        card["flags"].append("No consolidated results filed (company reports standalone only): both views are the same business.")
    if s and c and s["ttm_revenue_cr"] and c["ttm_revenue_cr"]:
        share = s["ttm_revenue_cr"] / c["ttm_revenue_cr"]
        card["standalone_share_of_group_revenue"] = share
        if share < 0.25:
            card["flags"].append(f"Standalone revenue is only {share*100:.0f}% of the group: the listed parent is mainly a "
                                 "holding company. Judge the business on CONSOLIDATED figures.")
    holding = card.get("standalone_share_of_group_revenue") is not None and card["standalone_share_of_group_revenue"] < 0.25
    for b, f in card["bases"].items():
        if not f:
            continue
        if holding and b == "standalone":
            f["unusual_quarters"] = []        # a holding company's standalone profit is just dividend timing
        for u in f.get("derived_quarters", []):
            card["flags"].append(f"{b}: {u} (the filing covered more than one quarter).")
        for u in f.get("eps_corrections", []):
            card["flags"].append(f"{b}: {u}." + (" TTM EPS, P/E and the investor checks use the corrected figure." if "used (from" in u else ""))
        for u in f.get("unusual_quarters", []):
            card["flags"].append(f"{b}: unusual quarter, likely one-off/exceptional item: {u}. Growth rates that include it are distorted; "
                                 "see 'TTM profit before exceptional items & tax'.")
        if f["loss_quarters_5y"]:
            card["flags"].append(f"{b}: {f['loss_quarters_5y']} loss-making quarter(s) in the last 5 years.")
        if f["missing_quarters_in_history"]:
            card["flags"].append(f"{b}: {f['missing_quarters_in_history']} quarter(s) missing in the data (TTM may be unavailable around them).")
        if f["other_accounting_quarters"]:
            card["flags"].append(f"{b}: {f['other_accounting_quarters']} older quarter(s) use another accounting format; their revenue and "
                                 "profit are left out because the two cannot be compared.")
        if pd.Timestamp(f["latest_published"]) < asof - pd.Timedelta(days=150):
            card["flags"].append(f"{b}: latest results are stale (published {f['latest_published']}).")
    nq = max((f.get("quarters_of_data", 0) for f in card["bases"].values() if f), default=0)
    if 0 < nq < 12:
        card["flags"].append(f"Short history: only {nq} quarters of results. Growth "
                             "rates, own-history percentiles, the reverse-DCF comparison and several Graham/Buffett/Lynch "
                             "checks need 3–10 years and are shown as 'not enough data'.")
    if peers:
        card["peers"] = peer_snapshot(D, symbol, asof)
    card["investors"] = {b: investor_views(card, b, bond_yield) for b in BASES}
    return card


# ── balance sheet, returns on capital, cash flow ─────────────────────────────

def _mean(values) -> float | None:
    v = [x for x in values if x is not None and not pd.isna(x)]
    return float(np.mean(v)) if v else None


def _ttm_to(q: pd.DataFrame, col: str, date) -> float | None:
    """Sum of the 4 quarters ending at `date` (not point-in-time: used for ratios AT a balance-sheet date)."""
    qi = quarter_index(date)
    x = q[q.q.isin(range(qi - 3, qi + 1))][col].dropna()
    return float(x.sum()) if len(x) == 4 else None


def balance_facts(D: Store, symbol: str, basis: str, price: float, q: pd.DataFrame, fy: list) -> dict | None:
    bs = D.balance_sheets(symbol, basis)
    if bs.empty:
        return None
    shares = q.shares.dropna().iloc[-1] if q.shares.notna().any() else None
    last = bs.iloc[-1]
    fmt = last.format
    prior = bs[bs.date == last.date - pd.DateOffset(years=1)]
    prior = prior.iloc[0] if len(prior) else None

    points = []                                         # ROE / ROCE (or ROA) at every balance-sheet date
    for r in bs.itertuples():
        np_owner = _ttm_to(q, "eps_adj", r.date)
        np_owner = np_owner * shares / 1e7 if np_owner is not None and shares else None
        pr = bs[bs.date == r.date - pd.DateOffset(years=1)]
        eq = _mean([r.equity_owners_cr] + ([pr.iloc[0].equity_owners_cr] if len(pr) else []))
        roe = np_owner / eq if np_owner is not None and eq and eq > 0 else None
        if fmt == "company":
            ebit = None
            pbt, fin = _ttm_to(q, "pbt_lakh", r.date), _ttm_to(q, "finance_cost_lakh", r.date)
            if pbt is not None:
                ebit = (pbt + (fin or 0)) / 100
            ce_now = r.equity_total_cr + r.debt_cr
            ce = _mean([ce_now] + ([pr.iloc[0].equity_total_cr + pr.iloc[0].debt_cr] if len(pr) else []))
            ret2 = ebit / ce if ebit is not None and ce and ce > 0 else None
        else:
            npt = _ttm_to(q, "net_profit_lakh", r.date)
            ta = _mean([r.total_assets_cr] + ([pr.iloc[0].total_assets_cr] if len(pr) else []))
            ret2 = (npt / 100) / ta if npt is not None and ta else None
        points.append({"date": str(r.date.date()), "roe": roe, "roce_or_roa": ret2})

    bvps = last.equity_owners_cr * 1e7 / shares if shares and last.equity_owners_cr else None
    out = {"format": fmt, "bs_date": str(last.date.date()), "equity_cr": last.equity_owners_cr,
           "bvps": bvps, "pb": price / bvps if bvps and bvps > 0 else None,
           "roe": points[-1]["roe"], "roce": points[-1]["roce_or_roa"] if fmt == "company" else None,
           "roa": points[-1]["roce_or_roa"] if fmt != "company" else None, "returns_history": points,
           "debt_cr": last.debt_cr, "cash_cr": last.cash_cr,
           "net_debt_cr": last.debt_cr - last.cash_cr,
           "debt_equity": (last.debt_cr / last.equity_total_cr) if fmt == "company" and last.debt_cr is not None and last.equity_total_cr else None,
           "current_ratio": (last.current_assets_cr / last.current_liabilities_cr) if fmt == "company" and last.current_liabilities_cr else None,
           "lt_debt_vs_net_current_assets": (last.lt_debt_cr / (last.current_assets_cr - last.current_liabilities_cr))
               if fmt == "company" and last.lt_debt_cr is not None and last.current_assets_cr and (last.current_assets_cr - last.current_liabilities_cr) > 0 else None,
           "net_current_assets_cr": (last.current_assets_cr - last.current_liabilities_cr) if fmt == "company" and last.current_liabilities_cr else None,
           "market_cap_cr": price * shares / 1e7 if shares else None}
    # cash flow: latest full year, and TTM when a later half-year exists
    cf = D.cash_flows(symbol, basis)
    fy_cf = cf[cf.months == 12]
    if len(fy_cf):
        f = fy_cf.iloc[-1]
        fyn = f.period_end.year
        np_fy = next((r["np_cr"] for r in fy if r["fy"] == fyn), None)
        ocf, capex = f.ocf_cr, f.capex_cr
        h1 = cf[(cf.months == 6) & (cf.period_end > f.period_end)]
        h1p = cf[(cf.months == 6) & (cf.period_end == f.period_end - pd.DateOffset(months=6))]
        label = f"FY{fyn % 100}"
        if len(h1) and len(h1p):
            ocf = f.ocf_cr + h1.iloc[-1].ocf_cr - h1p.iloc[0].ocf_cr
            capex = f.capex_cr + h1.iloc[-1].capex_cr - h1p.iloc[0].capex_cr
            label = f"TTM to {h1.iloc[-1].period_end.date()}"
        out.update({"cf_period": label, "ocf_cr": ocf, "capex_cr": capex,
                    "fcf_cr": ocf - capex if fmt == "company" else None,
                    "cash_conversion": (f.ocf_cr / np_fy) if fmt == "company" and np_fy and np_fy > 0 else None,
                    "cash_conversion_fy": label if label.startswith("FY") else f"FY{fyn % 100}"})
        if out.get("fcf_cr") is not None and out["market_cap_cr"]:
            out["fcf_yield"] = out["fcf_cr"] / out["market_cap_cr"]
    return _known(out)


# ── investor views: each investor's own published rules, pass/fail with numbers ─

def _fy_eps(f: dict) -> list:
    return [r["eps"] for r in f.get("fy_table_all", [])]


def investor_views(card: dict, basis: str, bond_yield: float = BOND_YIELD) -> dict | None:
    f = card["bases"].get(basis)
    if not f:
        return None
    b = f.get("balance") or {}
    price, dv = card["price"]["price"], card["dividends"]
    lender = b.get("format") in ("bank", "lender")
    eps, bvps, pe, pb = f.get("ttm_eps"), b.get("bvps"), f.get("pe"), b.get("pb")
    fy_eps = [e for e in _fy_eps(f) if e is not None]
    g5 = f.get("eps_cagr_5y")
    yld = dv.get("yield")
    chk = lambda ok: None if ok is None else bool(ok)
    # a rule without its input is "no data", never a fail
    atleast = lambda x, limit: None if x is None else bool(x >= limit)
    atmost = lambda x, limit: None if x is None else bool(x <= limit)
    streak = dv.get("years_paid_streak")
    nca, ltd = b.get("net_current_assets_cr"), b.get("lt_debt_vs_net_current_assets")
    roe, roe_text = b.get("roe"), _pc(b.get("roe"))
    if roe is None and b.get("equity_cr") is not None and b["equity_cr"] <= 0:
        roe, roe_text = -1.0, "negative equity"
    cash, cash_text = b.get("cash_conversion"), "—"
    if cash is not None:
        cash_text = f"{cash * 100:.0f}% ({b.get('cash_conversion_fy')})"
    elif b.get("ocf_cr") is not None and fy_eps and fy_eps[-1] <= 0:
        cash, cash_text = -1.0, "loss-making year"

    # Benjamin Graham — defensive investor (The Intelligent Investor, ch. 14) + Graham Number + revised formula
    avg3 = np.mean(fy_eps[-3:]) if len(fy_eps) >= 3 else None
    first3 = np.mean(fy_eps[:3]) if len(fy_eps) >= 9 else None
    pe3 = price / avg3 if avg3 and avg3 > 0 else None
    graham = {
        "Adequate size (TTM revenue ≥ ₹2,000 Cr)": (atleast(f.get("ttm_revenue_cr"), 2000), "—" if f.get("ttm_revenue_cr") is None else f"₹{f['ttm_revenue_cr']:,.0f} Cr"),
        "Current ratio ≥ 2": (None if lender else atleast(b.get("current_ratio"), 2),
                              "n/a (lender)" if lender else (f"{b['current_ratio']:.2f}" if b.get("current_ratio") else "—")),
        "Long-term debt ≤ net current assets": (None if lender else False if nca is not None and nca <= 0 else atmost(ltd, 1),
                                                "n/a (lender)" if lender else "net current assets ≤ 0" if nca is not None and nca <= 0 else "—" if ltd is None else f"{ltd:.2f}×"),
        f"No loss year ({len(fy_eps)} FY of data; Graham asked 10)": (chk(min(fy_eps) > 0) if len(fy_eps) >= 5 else None,
                                                                       f"lowest FY EPS {min(fy_eps):.2f}" if len(fy_eps) >= 5 else f"only {len(fy_eps)} FY of data"),
        f"Dividends every year (6+ FY; Graham asked 20)": (atleast(streak, 6), "—" if streak is None else f"{streak} consecutive FY in data"),
        "EPS growth ≥ 33% over ~10 years (3-yr averages)": (chk(avg3 / first3 >= 1.33) if avg3 and first3 and first3 > 0 else None,
                                                             f"{(avg3 / first3 - 1) * 100:+.0f}%" if avg3 and first3 and first3 > 0 else "not enough history"),
        "P/E ≤ 15 (on 3-year average EPS)": ((chk(pe3 is not None and pe3 <= 15), f"{pe3:.1f}" if pe3 else "3-yr average EPS ≤ 0")
                                             if avg3 is not None else (None, f"only {len(fy_eps)} FY of data")),
        "P/B ≤ 1.5, or P/E × P/B ≤ 22.5": (chk(pb is not None and pe is not None and (pb <= 1.5 or pe * pb <= 22.5)) if pb and pe else None,
                                           f"P/B {pb:.2f}, P/E×P/B {pe * pb:.1f}" if pb and pe else "—"),
    }
    gnum = np.sqrt(22.5 * eps * bvps) if eps and bvps and eps > 0 and bvps > 0 else None
    g_used = max(0.0, min(15.0, g5 * 100)) if g5 is not None else None
    gform = eps * (8.5 + 2 * g_used) * 4.4 / (bond_yield * 100) if eps and eps > 0 and g_used is not None else None

    # Warren Buffett — business-quality tests from his letters
    roe_hist = [p["roe"] for p in b.get("returns_history", []) if p["roe"] is not None]
    norm_pe = f.get("pe_normalised") or pe
    ey = 1 / norm_pe if norm_pe else None
    buffett = {
        "ROE ≥ 15% (latest, owners' equity)": (atleast(roe, 0.15), roe_text),
        f"ROE ≥ 15% at every balance-sheet date in data ({len(roe_hist)})": (chk(roe_hist and min(roe_hist) >= 0.15) if roe_hist else None,
                                                                         ", ".join(_pc(x) for x in roe_hist) or "—"),
        ("ROA ≥ 1% (lenders)" if lender else "ROCE ≥ 15%"): (atleast(b.get("roa"), 0.01) if lender else atleast(b.get("roce"), 0.15),
                                                            _pc(b.get("roa") if lender else b.get("roce"))),
        "Low debt: debt/equity ≤ 0.5": (None if lender else atmost(b.get("debt_equity"), 0.5),
                                       "n/a (lender)" if lender else (f"{b['debt_equity']:.2f}" if b.get("debt_equity") is not None else "—")),
        "Consistent profits: no loss quarter in 5 y and profit up YoY in ≥ 70% of quarters":
            ((chk(f["loss_quarters_5y"] == 0 and _ratio(f["np_up_yoy_quarters_5y"]) >= 0.7), f"losses {f['loss_quarters_5y']}, up {f['np_up_yoy_quarters_5y']}")
             if _yoy_n(f["np_up_yoy_quarters_5y"]) >= 8 else (None, f"not enough data (losses {f['loss_quarters_5y']}, up {f['np_up_yoy_quarters_5y']}; needs ≥ 8 YoY comparisons)")),
        "Profits backed by cash: operating cash flow ≥ 80% of net profit": (None if lender else atleast(cash, 0.8),
                                                                           "n/a (lender)" if lender else cash_text),
        f"Earnings yield ≥ 10-yr G-sec ({bond_yield * 100:.1f}%)": (None if eps is None else chk(ey is not None and ey >= bond_yield), "loss" if eps is not None and eps <= 0 else _pc(ey)),
    }
    if not lender and b.get("fcf_yield") is not None:
        buffett[f"Owner-earnings (free cash flow) yield ≥ G-sec ({b.get('cf_period')})"] = (chk(b["fcf_yield"] >= bond_yield), _pc(b["fcf_yield"]))

    # Peter Lynch — PEG and dividend-adjusted PEG (One Up on Wall Street)
    peg = pe / (g5 * 100) if pe and g5 and g5 > 0 else None
    dpeg = (g5 * 100 + yld * 100) / pe if pe and g5 is not None and yld is not None else None
    cat = None
    if g5 is not None:
        cat = "slow grower (< 5%)" if g5 < 0.05 else "stalwart (5–15%)" if g5 < 0.15 else "fast grower (≥ 15%)"
    if card.get("sector") in CYCLICAL:
        cat = (cat + "; " if cat else "") + "cyclical sector: judge P/E against the commodity cycle, not growth"
    lynch = {"Category (5-y EPS CAGR)": cat or "—",
             "PEG = P/E ÷ growth (< 1 attractive, > 2 expensive)": f"{peg:.2f}" if peg else "— (no positive growth)" if g5 is not None else "—",
             "(Growth + dividend yield) ÷ P/E (≥ 2 great, ≥ 1.5 good, < 1 poor)": f"{dpeg:.2f}" if dpeg is not None else "— (no 5-y growth history)" if g5 is None else "—",
             "Net cash per share": (f"₹{-(b['net_debt_cr']) * 1e7 / (b['market_cap_cr'] * 1e7 / price):,.1f}" if b.get("net_debt_cr") is not None
                                    and b["net_debt_cr"] < 0 and b.get("market_cap_cr") else ("net debt" if b.get("net_debt_cr") else "—"))}
    return {"graham": graham, "graham_score": f"{sum(1 for v, _ in graham.values() if v)}/{sum(1 for v, _ in graham.values() if v is not None)}",
            "graham_number": gnum, "graham_formula": gform, "graham_formula_inputs": {"eps": eps, "growth_pct": g_used, "bond_yield_pct": bond_yield * 100},
            "buffett": buffett, "buffett_score": f"{sum(1 for v, _ in buffett.values() if v)}/{sum(1 for v, _ in buffett.values() if v is not None)}",
            "lynch": lynch, "peg": peg, "dividend_adjusted_peg": dpeg}


def _pc(x):
    return "—" if x is None else f"{x * 100:.1f}%"


def _ratio(s: str) -> float:
    a, b = s.split("/")
    return int(a) / int(b) if int(b) else 0.0


def _yoy_n(s: str) -> int:
    """Number of year-on-year comparisons in an 'up/total' string."""
    return int(s.split("/")[1])
