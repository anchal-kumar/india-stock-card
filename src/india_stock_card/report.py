"""Render a card (dict from analysis.build_card) as Markdown tables."""
from __future__ import annotations


def _p(x, d=1, sign=False):
    if x is None:
        return "—"
    return f"{x*100:+.{d}f}%" if sign else f"{x*100:.{d}f}%"


def _n(x, d=1, pre=""):
    if x is None:
        return "—"
    try:
        return f"{pre}{x:,.{d}f}"
    except (TypeError, ValueError):
        return str(x)


def _pct_word(p, cheap_low=True):
    if p is None:
        return "—"
    if cheap_low:
        return f"{_ord(p)} ({'cheaper' if p <= 50 else 'dearer'} than {100-p if p <= 50 else p:.0f}% of history)"
    return f"{_ord(p)} (higher than {p:.0f}% of history)"


def render(card: dict) -> str:
    s, c = card["bases"].get("standalone"), card["bases"].get("consolidated")
    B = [("Standalone", s), ("Consolidated", c)]
    pr, dv = card["price"], card["dividends"]
    title = f"{card['name']} ({card['symbol']})" if card.get("name") else card["symbol"]
    L = [f"# {title}: stock card, {card['asof']}", ""]
    L += [f"Sector: {card['sector'] or '—'} | Price ₹{pr['price']:,.2f} (close of {pr['price_date']}) | "
          f"52-week range ₹{pr['low_52w']:,.1f} – ₹{pr['high_52w']:,.1f}", ""]
    if card["flags"]:
        L += ["## ⚠️ Read first"] + [f"- {f}" for f in card["flags"]] + [""]

    L += ["## 1. Business facts (TTM = last 4 published quarters)", "",
          "| Metric | Standalone | Consolidated |", "|---|---|---|"]
    rows = [("Latest quarter (published)", lambda f: f"{f['latest_quarter']} ({f['latest_published']})"),
            ("TTM revenue", lambda f: _n(f["ttm_revenue_cr"], 0, "₹") + " Cr"),
            ("TTM net profit", lambda f: _n(f["ttm_np_cr"], 0, "₹") + " Cr"),
            ("TTM EPS", lambda f: _n(f["ttm_eps"], 2, "₹")),
            ("TTM revenue growth vs a year ago", lambda f: _p(f["ttm_revenue_growth"], sign=True)),
            ("TTM net profit growth", lambda f: _p(f["ttm_np_growth"], sign=True)),
            ("TTM profit before exceptional items & tax", lambda f: _n(f["ttm_core_pbt_cr"], 0, "₹") + " Cr" if f["ttm_core_pbt_cr"] is not None else "—"),
            ("  … its growth vs a year ago", lambda f: _p(f["ttm_core_pbt_growth"], sign=True)),
            ("Revenue CAGR 3y / 5y (FY)", lambda f: f"{_p(f['rev_cagr_3y'])} / {_p(f['rev_cagr_5y'])}"),
            ("Net profit CAGR 3y / 5y (FY)", lambda f: f"{_p(f['np_cagr_3y'])} / {_p(f['np_cagr_5y'])}"),
            ("EPS CAGR 3y / 5y (FY)", lambda f: f"{_p(f['eps_cagr_3y'])} / {_p(f['eps_cagr_5y'])}"),
            ("Net margin TTM / 5y median", lambda f: f"{_p(f['np_margin_ttm'])} / {_p(f['np_margin_median_5y'])}"),
            ("Quarters with profit up YoY (5y)", lambda f: f["np_up_yoy_quarters_5y"]),
            ("Loss quarters (5y)", lambda f: f"{f['loss_quarters_5y']} of {f['quarters_5y']}"),
            ("Interest cover TTM ((PBT+interest)/interest)", lambda f: "n/a (lender)" if card.get("sector") == "Financial Services"
             else (_n(f["interest_cover_ttm"], 1) + "×" if f["interest_cover_ttm"] else "—")),
            ]
    for name, fn in rows:
        L.append(f"| {name} | " + " | ".join(fn(f) if f else "not filed" for _, f in B) + " |")
    if card.get("standalone_share_of_group_revenue") is not None:
        L.append(f"| Standalone share of group revenue | {_p(card['standalone_share_of_group_revenue'], 0)} | |")
    L.append("")

    L += ["## 2. Valuation vs its OWN history and vs sector peers", "",
          "| Metric | Standalone | Consolidated |", "|---|---|---|"]
    for key, name in (("pe", "P/E"), ("ps", "P/S")):
        L.append(f"| {name} now | " + " | ".join(_n(f[key], 1) if f else "—" for _, f in B) + " |")
        if key == "pe" and any(f and f.get("pe_normalised") for _, f in B):
            L.append("| P/E on normalised profit (one-offs removed, approx.) | " + " | ".join(
                f"{_n(f['pe_normalised'], 1)} (normalised EPS = {f['normalised_eps_ratio']*100:.0f}% of reported)"
                if f and f.get("pe_normalised") else "—" for _, f in B) + " |")
        L.append(f"| {name} own-history median (months) | " + " | ".join(
            f"{_n(f[key+'_history']['median'], 1)} ({f[key+'_history']['months']} m)" if f else "—" for _, f in B) + " |")
        L.append(f"| {name} percentile in own history | " + " | ".join(
            _pct_word(f[key + "_history"]["pct"]) if f else "—" for _, f in B) + " |")
        if any(f and f.get(key + "_history_full") for _, f in B):
            L.append(f"| {name} percentile, full history incl. pre-event | " + " | ".join(
                f"{_pct_word(f[key+'_history_full']['pct'])}, median {_n(f[key+'_history_full']['median'], 1)} ({f[key+'_history_full']['months']} m)"
                if f and f.get(key + "_history_full") else "—" for _, f in B) + " |")
    pe = card.get("peers") or {}
    if pe.get("sector"):
        L.append(f"| P/E sector median (rank, low = cheap) | {_n(pe.get('pe_standalone_median'), 1)} ({pe.get('pe_standalone_rank', '—')}) | "
                 f"{_n(pe.get('pe_consolidated_median'), 1)} ({pe.get('pe_consolidated_rank', '—')}) |")
        L.append(f"| P/S sector median (rank) | {_n(pe.get('ps_standalone_median'), 2)} ({pe.get('ps_standalone_rank', '—')}) | "
                 f"{_n(pe.get('ps_consolidated_median'), 2)} ({pe.get('ps_consolidated_rank', '—')}) |")
    L.append(f"| Earnings yield (1/PE) | " + " | ".join(_p(f["earnings_yield"]) if f else "—" for _, f in B) + " |")
    L += ["", f"Peers: {pe.get('sector') or 'no sector mapping'} ({pe.get('n_peers', 0)} companies in the data folder, this one included; medians need 3).", ""]

    L += render_balance_and_investors(card)
    L += ["## 3. What growth is the price assuming? (reverse DCF)", "",
          "EPS growth for 10 years (then 5%) that makes today's price fair, at each required return. "
          "Earnings are treated as cash to shareholders; for capital-hungry companies the real hurdle is higher.", "",
          "| Required return | Standalone | Consolidated |", "|---|---|---|"]
    for r in ("11%", "12%", "13%"):
        L.append(f"| {r} | " + " | ".join(_p(f["reverse_dcf"][r], sign=True) if f else "—" for _, f in B) + " |")
    L.append("| Delivered EPS CAGR 3y / 5y | " + " | ".join(
        f"{_p(f['eps_cagr_3y'], sign=True)} / {_p(f['eps_cagr_5y'], sign=True)}" if f else "—" for _, f in B) + " |")
    L.append("")
    L += render_investors(card)

    L += ["## 4. Dividends (on today's share basis)", "", "No actions.csv, so dividends are unknown.", ""] if dv.get("available") is False else ["## 4. Dividends (on today's share basis)", "",
          "| Metric | Value |", "|---|---|",
          f"| Dividend, last 12 months | ₹{dv['ttm_dps']:.2f} per share |",
          f"| Yield now | {_p(dv['yield'], 2)} |",
          f"| Yield percentile in own history | {_pct_word((dv['yield_history'] or {}).get('pct'), cheap_low=False)} |",
          f"| Own-history median yield | {_p((dv['yield_history'] or {}).get('median'), 2)} |",
          *( [f"| Yield percentile / median, full history incl. pre-event | {_pct_word(dv['yield_history_full'].get('pct'), cheap_low=False)}, "
              f"median {_p(dv['yield_history_full'].get('median'), 2)} |"] if dv.get("yield_history_full") else [] ),
          f"| Consecutive financial years paid | {dv['years_paid_streak']} |",
          f"| Cuts of more than 10% (last 5 FYs) | {dv['cuts_last_5y']} |",
          f"| Payout ratio, median of last 3 FYs (dividends paid in FY ÷ FY EPS) | standalone {_p(dv['payout_median_3y'].get('standalone'), 0)}, "
          f"consolidated {_p(dv['payout_median_3y'].get('consolidated'), 0)} |", ""]
    fy = dv.get("fy_dps") or {}
    L += [] if not fy else ["| " + " | ".join(f"FY{y % 100}" for y in fy) + f" | FY{list(dv['fy_in_progress'])[0] % 100} so far |",
          "|" + "---|" * (len(fy) + 1),
          "| " + " | ".join(f"{v:.2f}" for v in fy.values()) + f" | {list(dv['fy_in_progress'].values())[0]:.2f} |", ""]

    L += ["## 5. Price and total return (dividends added back)", "", "| Period | Price CAGR | Total return CAGR |", "|---|---|---|"]
    for y in (1, 3, 5):
        if f"price_cagr_{y}y" in pr:
            L.append(f"| {y} year | {_p(pr[f'price_cagr_{y}y'], sign=True)} | {_p(pr.get(f'total_return_cagr_{y}y'), sign=True)} |")
    L.append("")

    for name, f in B:
        if not f:
            continue
        L += [f"## 6{'a' if name == 'Standalone' else 'b'}. {name}: last 8 quarters and financial years", "",
              "| Quarter | Published | Revenue ₹Cr | Net profit ₹Cr | EPS (as filed) |", "|---|---|---|---|---|"]
        L += [f"| {r['quarter_end']} | {r['published']} | {_n(r['revenue_cr'], 0)} | {_n(r['np_cr'], 0)} | {_n(r['eps_basic'], 2)} |"
              for r in f["quarters_table"]]
        L += ["", "| FY | Revenue ₹Cr | Net profit ₹Cr | EPS (today's share basis) |", "|---|---|---|---|"]
        L += [f"| FY{int(r['fy']) % 100} | {_n(r['revenue_cr'], 0)} | {_n(r['np_cr'], 0)} | {_n(r['eps'], 2)} |" for r in f["fy_table"]]
        L.append("")

    if card["events"]:
        L += ["## 7. Corporate events (non-dividend)", ""] + [f"- {e['ex_date']}: {e['subject']}" for e in card["events"]] + [""]
    return "\n".join(L)


def render_summary(cards: list[dict]) -> str:
    L = ["# Summary", "", "| Stock | Price | P/E std / cons | P/E percentile std / cons | Implied EPS growth @12% std / cons | "
         "EPS CAGR 5y std / cons | Dividend yield | Yield pct | Flags |", "|---|---|---|---|---|---|---|---|---|"]
    for k in cards:
        s, c = k["bases"].get("standalone"), k["bases"].get("consolidated")
        g = lambda f, key: f[key] if f else None
        pct = lambda f: (f["pe_history"]["pct"] if f else None)
        L.append(f"| {k['symbol']} | ₹{k['price']['price']:,.1f} | {_n(g(s,'pe'),1)} / {_n(g(c,'pe'),1)} | "
                 f"{_n(pct(s),0)} / {_n(pct(c),0)} | {_p(s['reverse_dcf']['12%'] if s else None, sign=True)} / "
                 f"{_p(c['reverse_dcf']['12%'] if c else None, sign=True)} | {_p(g(s,'eps_cagr_5y'), sign=True)} / "
                 f"{_p(g(c,'eps_cagr_5y'), sign=True)} | {_p(k['dividends'].get('yield'), 2)} | "
                 f"{_n((k['dividends'].get('yield_history') or {}).get('pct'), 0)} | {len(k['flags'])} |")
    return "\n".join(L)


def _mark(v):
    return "✅" if v is True else ("❌" if v is False else "—")


def render_balance_and_investors(card: dict) -> list:
    s, c = card["bases"].get("standalone"), card["bases"].get("consolidated")
    B = [("Standalone", s), ("Consolidated", c)]
    bal = lambda f: (f or {}).get("balance") or {}
    pe = card.get("peers") or {}
    L = ["## 2b. Balance sheet, returns on capital, cash flow", "",
         "| Metric | Standalone | Consolidated |", "|---|---|---|"]
    rows = [
        ("Balance-sheet date", lambda b: f"{b['bs_date']} ({b['format']})"),
        ("Shareholders' equity (owners)", lambda b: _n(b.get("equity_cr"), 0, "₹") + " Cr"),
        ("Book value per share", lambda b: _n(b.get("bvps"), 1, "₹")),
        ("Price / book", lambda b: _n(b.get("pb"), 2)),
        ("ROE (TTM profit ÷ avg owners' equity)", lambda b: _p(b.get("roe"))),
        ("ROE at each balance-sheet date", lambda b: ", ".join(f"{p['date'][2:7]}: {_p(p['roe'], 0)}" for p in b.get("returns_history", []))),
        ("ROCE (TTM EBIT ÷ avg equity + debt)", lambda b: "n/a (lender)" if b.get("format") != "company" else _p(b.get("roce"))),
        ("ROA (lenders: TTM profit ÷ avg assets)", lambda b: _p(b.get("roa"), 2) if b.get("format") != "company" else "—"),
        ("Borrowings / cash / net debt", lambda b: f"₹{_n(b.get('debt_cr'), 0)} / ₹{_n(b.get('cash_cr'), 0)} / ₹{_n(b.get('net_debt_cr'), 0)} Cr"),
        ("Debt / equity", lambda b: "n/a (lender)" if b.get("format") != "company" else _n(b.get("debt_equity"), 2)),
        ("Current ratio", lambda b: "n/a (lender)" if b.get("format") != "company" else _n(b.get("current_ratio"), 2)),
        ("Operating cash flow / capex / free cash flow", lambda b: f"₹{_n(b.get('ocf_cr'), 0)} / ₹{_n(b.get('capex_cr'), 0)} / ₹{_n(b.get('fcf_cr'), 0)} Cr ({b.get('cf_period', '—')})"),
        ("Cash conversion (operating cash flow ÷ net profit)", lambda b: f"{_p(b.get('cash_conversion'), 0)} ({b.get('cash_conversion_fy', '—')})" if b.get("cash_conversion") else "—"),
        ("Free-cash-flow yield (FCF ÷ market cap)", lambda b: _p(b.get("fcf_yield"))),
    ]
    for name, fn in rows:
        L.append(f"| {name} | " + " | ".join(fn(bal(f)) if bal(f) else "no balance sheet" for _, f in B) + " |")
    if pe.get("sector"):
        lender = any((bal(f) or {}).get("format") not in (None, "company") for _, f in B)
        last = ("roa", "ROA (lender peers only)", lambda x: _p(x, 2)) if lender else ("roce", "ROCE (non-lender peers)", _p)
        for key, name, fmt in (("pb", "P/B", lambda x: _n(x, 2)), ("roe", "ROE", _p), last):
            L.append(f"| Sector median {name} (rank) | " + " | ".join(
                f"{fmt(pe.get(f'{key}_{b}_median'))} ({pe.get(f'{key}_{b}_rank', '—')})" for b in ("standalone", "consolidated")) + " |")
    L += ["", "Ranks: P/B low = cheap; ROE/ROCE low = weak (e.g. 3/20 = third lowest). Sector medians need peers' balance sheets. "
          "Capex = property, plant & equipment + intangibles (incl. under development) + investment property; "
          "'other long-term assets' is excluded because companies also use it for long-term deposits. Free cash flow is approximate.", ""]

    return L


def render_investors(card: dict) -> list:
    L = []
    iv = card.get("investors") or {}
    vs, vc = iv.get("standalone"), iv.get("consolidated")
    if not (vs or vc):
        return L
    L += ["## 3b. What would Graham, Buffett and Lynch look at?", "",
          "Each investor's own published rules, applied to both financial views. ✅ pass, ❌ fail, — not applicable or no data. "
          "No averaged 'fair value'.", ""]
    for key, title, score in (("graham", "Benjamin Graham — defensive investor checklist", "graham_score"),
                              ("buffett", "Warren Buffett — business quality", "buffett_score")):
        names = list((vs or vc)[key].keys())
        L += [f"### {title} (score: standalone {vs[score] if vs else '—'}, consolidated {vc[score] if vc else '—'})", "",
              "| Rule | Standalone | Consolidated |", "|---|---|---|"]
        for n in names:
            cells = []
            for v in (vs, vc):
                if not v:
                    cells.append("—"); continue
                ok, val = v[key].get(n, (None, "—"))
                cells.append(f"{_mark(ok)} {val}")
            L.append(f"| {n} | " + " | ".join(cells) + " |")
        if key == "graham":
            L.append("| Graham Number √(22.5 × EPS × book value/share) | " + " | ".join(
                _n(v["graham_number"], 1, "₹") if v else "—" for v in (vs, vc)) + " |")
            L.append("| Graham formula EPS × (8.5 + 2g) × 4.4 ÷ bond yield | " + " | ".join(
                (f"{_n(v['graham_formula'], 1, '₹')} (g {v['graham_formula_inputs']['growth_pct']:.1f}%, yield {v['graham_formula_inputs']['bond_yield_pct']:.1f}%)"
                 if v and v["graham_formula"] else "—") for v in (vs, vc)) + " |")
            L += ["", f"Price today ₹{card['price']['price']:,.2f}. Graham Number and formula are Graham's own rough ceilings, shown for reference; "
                  "the formula depends heavily on the growth rate and bond yield used.", ""]
        else:
            L.append("")
    names = list((vs or vc)["lynch"].keys())
    L += ["### Peter Lynch — growth at a reasonable price", "", "| Measure | Standalone | Consolidated |", "|---|---|---|"]
    for n in names:
        L.append(f"| {n} | " + " | ".join((v["lynch"].get(n, "—") if v else "—") for v in (vs, vc)) + " |")
    L.append("")
    return L


# ══════════════════════════════════════════════════════════════════════════════
#  Side-by-side comparison: metrics as rows, one column per stock
# ══════════════════════════════════════════════════════════════════════════════

def _rs(x, d=0):
    return "—" if x is None else f"₹{x:,.{d}f}"


def _cr(x):
    return "—" if x is None else f"₹{x:,.0f} Cr"


def _x(x, d=2):
    return "—" if x is None else f"{x:.{d}f}×"


def _vs_price(value, price):
    """'₹326 (price 1% below)' — a reference level vs today's price."""
    if value is None or not price:
        return "—"
    gap = price / value - 1
    return f"₹{value:,.0f} (price {abs(gap)*100:.0f}% {'above' if gap > 0 else 'below'})"


def _ord(p):
    if p is None:
        return "—"
    n = int(round(p))
    suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf} pct"


def compare_rows(cards: list[dict], basis: str = "consolidated") -> list[tuple[str, str, list[str]]]:
    """[(section, metric, [value per stock])]. Uses `basis`, falling back to the other basis per stock
    (marked ˢ = standalone / ᶜ = consolidated) when that company has no such figures."""
    other = "standalone" if basis == "consolidated" else "consolidated"
    mark = {"standalone": "ˢ", "consolidated": "ᶜ"}
    rows: list[tuple[str, str, list[str]]] = []

    def add(section, metric, fn):
        vals = []
        for k in cards:
            b = basis if k["bases"].get(basis) else other
            f = k["bases"].get(b) or {}
            inv = (k.get("investors") or {}).get(b) or {}
            try:
                v = fn(k, f, f.get("balance") or {}, inv, b)
            except Exception:
                v = "—"
            vals.append(v + (mark[b] if b != basis and v != "—" else ""))
        rows.append((section, metric, vals))

    P = "1. Price & returns"
    add(P, "Price (close)", lambda k, f, bal, inv, b: f"{_rs(k['price']['price'], 2)} ({k['price']['price_date']})")
    add(P, "Sector", lambda k, f, bal, inv, b: k.get("sector") or "—")
    add(P, "52-week low – high", lambda k, f, bal, inv, b: f"{_rs(k['price']['low_52w'])} – {_rs(k['price']['high_52w'])}")
    add(P, "Below 52-week high", lambda k, f, bal, inv, b: _p(1 - k["price"]["price"] / k["price"]["high_52w"]))
    for y in (1, 3, 5):
        add(P, f"Total return {y}y (per year, dividends added)",
            lambda k, f, bal, inv, b, y=y: _p(k["price"].get(f"total_return_cagr_{y}y"), sign=True))

    G = "2. Size & growth"
    add(G, "Latest quarter (published)", lambda k, f, bal, inv, b: f"{f['latest_quarter']} ({f['latest_published']})")
    add(G, "Revenue TTM", lambda k, f, bal, inv, b: _cr(f.get("ttm_revenue_cr")))
    add(G, "Net profit TTM", lambda k, f, bal, inv, b: _cr(f.get("ttm_np_cr")))
    add(G, "Market cap", lambda k, f, bal, inv, b: _cr(bal.get("market_cap_cr")))
    add(G, "Revenue growth TTM (vs a year ago)", lambda k, f, bal, inv, b: _p(f.get("ttm_revenue_growth"), sign=True))
    add(G, "Net profit growth TTM", lambda k, f, bal, inv, b: _p(f.get("ttm_np_growth"), sign=True))
    add(G, "Revenue CAGR 3y / 5y", lambda k, f, bal, inv, b: f"{_p(f.get('rev_cagr_3y'))} / {_p(f.get('rev_cagr_5y'))}")
    add(G, "Net profit CAGR 3y / 5y", lambda k, f, bal, inv, b: f"{_p(f.get('np_cagr_3y'))} / {_p(f.get('np_cagr_5y'))}")
    add(G, "EPS CAGR 3y / 5y", lambda k, f, bal, inv, b: f"{_p(f.get('eps_cagr_3y'))} / {_p(f.get('eps_cagr_5y'))}")
    add(G, "Net margin TTM (5y median)", lambda k, f, bal, inv, b: f"{_p(f.get('np_margin_ttm'))} ({_p(f.get('np_margin_median_5y'))})")
    add(G, "Quarters with profit up YoY (5y)", lambda k, f, bal, inv, b: f.get("np_up_yoy_quarters_5y") or "—")
    add(G, "Loss quarters (5y)", lambda k, f, bal, inv, b: _n(f.get("loss_quarters_5y"), 0))

    V = "3. Valuation"
    peer = lambda k, key: (k.get("peers") or {}).get(key)
    add(V, "P/E now", lambda k, f, bal, inv, b: _n(f.get("pe"), 1))
    add(V, "P/E own-history median (percentile now)",
        lambda k, f, bal, inv, b: f"{_n(f['pe_history']['median'], 1)} ({_ord(f['pe_history']['pct'])})")
    add(V, "P/E sector median (rank, 1 = cheapest)",
        lambda k, f, bal, inv, b: f"{_n(peer(k, f'pe_{b}_median'), 1)} ({peer(k, f'pe_{b}_rank') or '—'})")
    add(V, "P/S now (own median)", lambda k, f, bal, inv, b: f"{_n(f.get('ps'), 2)} ({_n(f['ps_history']['median'], 2)})")
    add(V, "P/B (sector median)", lambda k, f, bal, inv, b: f"{_n(bal.get('pb'), 2)} ({_n(peer(k, f'pb_{b}_median'), 2)})")
    add(V, "Earnings yield (1/PE)", lambda k, f, bal, inv, b: _p(f.get("earnings_yield")))
    add(V, "Free-cash-flow yield", lambda k, f, bal, inv, b: _p(bal.get("fcf_yield")))
    add(V, "EPS growth the price assumes @12% (reverse DCF)", lambda k, f, bal, inv, b: _p(f["reverse_dcf"]["12%"], sign=True))
    add(V, "  …vs EPS growth delivered 5y", lambda k, f, bal, inv, b: _p(f.get("eps_cagr_5y"), sign=True))
    add(V, "PEG (Lynch; < 1 attractive)", lambda k, f, bal, inv, b: _n(inv.get("peg"), 2))
    add(V, "Graham Number (reference ceiling)", lambda k, f, bal, inv, b: _vs_price(inv.get("graham_number"), k["price"]["price"]))
    add(V, "Graham formula value (reference)", lambda k, f, bal, inv, b: _vs_price(inv.get("graham_formula"), k["price"]["price"]))

    Q = "4. Quality & balance sheet"
    add(Q, "ROE (sector median)", lambda k, f, bal, inv, b: f"{_p(bal.get('roe'))} ({_p(peer(k, f'roe_{b}_median'))})")
    add(Q, "ROCE (sector median)", lambda k, f, bal, inv, b: f"{_p(bal.get('roce'))} ({_p(peer(k, f'roce_{b}_median'))})")
    add(Q, "Debt / equity", lambda k, f, bal, inv, b: _x(bal.get("debt_equity")))
    add(Q, "Net debt (– = net cash)", lambda k, f, bal, inv, b: _cr(bal.get("net_debt_cr")))
    add(Q, "Interest cover TTM", lambda k, f, bal, inv, b: "n/a (lender)" if k.get("sector") == "Financial Services" else _x(f.get("interest_cover_ttm"), 1))
    add(Q, "Current ratio", lambda k, f, bal, inv, b: _n(bal.get("current_ratio"), 2))
    add(Q, "Cash conversion (operating cash flow ÷ profit)", lambda k, f, bal, inv, b: _p(bal.get("cash_conversion"), 0))
    add(Q, "Free cash flow TTM", lambda k, f, bal, inv, b: _cr(bal.get("fcf_cr")))

    I = "5. Investor checklists"
    add(I, "Graham defensive score", lambda k, f, bal, inv, b: inv.get("graham_score") or "—")
    add(I, "Buffett quality score", lambda k, f, bal, inv, b: inv.get("buffett_score") or "—")
    add(I, "Lynch category", lambda k, f, bal, inv, b: next(
        (v.split(";")[0] + (" — cyclical" if "cyclical" in v else "") for kk, v in (inv.get("lynch") or {}).items()
         if kk.startswith("Category")), "—"))
    add(I, "Lynch (growth + yield) ÷ P/E (≥ 1.5 good)", lambda k, f, bal, inv, b: next(
        (v for kk, v in (inv.get("lynch") or {}).items() if kk.startswith("(Growth")), "—"))

    D_ = "6. Dividends"
    dv = lambda k: k.get("dividends") or {}
    add(D_, "Dividend yield (own-history percentile)",
        lambda k, f, bal, inv, b: f"{_p(dv(k).get('yield'), 2)} ({_ord((dv(k).get('yield_history') or {}).get('pct'))})")
    add(D_, "Dividend per share, last 12 months", lambda k, f, bal, inv, b: _rs(dv(k).get("ttm_dps"), 2))
    add(D_, "Consecutive years paid / cuts > 10% (5y)",
        lambda k, f, bal, inv, b: f"{_n(dv(k).get('years_paid_streak'), 0)} / {_n(dv(k).get('cuts_last_5y'), 0)}")
    add(D_, "Payout ratio (3-FY median)", lambda k, f, bal, inv, b: _p((dv(k).get("payout_median_3y") or {}).get(b), 0))

    W = "7. Data warnings"
    add(W, "Warnings (details in the stock's card)", lambda k, f, bal, inv, b: str(len(k.get("flags") or [])))
    return rows


def _all_rows(cards, basis):
    rows = compare_rows(cards, basis)
    if any(k.get("extra") for k in cards):
        for sec, m, v in extra_compare_rows(cards, basis):
            idx = max((i for i, r in enumerate(rows) if r[0] == sec), default=None)
            if idx is None:                      # new section: before the next-numbered one
                idx = max(i for i, r in enumerate(rows) if r[0] < sec)
            rows.insert(idx + 1, (sec, m, v))
    return rows


def render_compare(cards: list[dict], basis: str = "consolidated") -> str:
    rows = _all_rows(cards, basis)
    head = "| Metric | " + " | ".join(k["symbol"] for k in cards) + " |"
    sep = "|---|" + "---|" * len(cards)
    L = [f"# Comparison ({basis} figures; ˢ/ᶜ = that company only has standalone/consolidated)", "",
         head, sep]
    sec = None
    for s, m, vals in rows:
        if s != sec:
            L.append(f"| **{s}** |" + " |" * len(cards))
            sec = s
        L.append(f"| {m} | " + " | ".join(vals) + " |")
    L += ["", "No fair-value verdicts on purpose: Graham levels are his own rough ceilings, shown for reference."]
    return "\n".join(L)


def compare_csv(cards: list[dict], basis: str = "consolidated") -> str:
    import csv, io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Section", "Metric"] + [k["symbol"] for k in cards])
    for s, m, vals in _all_rows(cards, basis):
        w.writerow([s, m.strip()] + vals)
    return buf.getvalue()


# ══════════════════════════════════════════════════════════════════════════════
#  Extra metrics — card section 8 and comparison rows
# ══════════════════════════════════════════════════════════════════════════════

def _pp(x):
    return "—" if x is None else f"{x:+.2f} pp"


def _pct_plain(x):
    return "—" if x is None else f"{x:.2f}%"


def render_extra(card: dict) -> str:
    x = card.get("extra") or {}
    if not x:
        return ""
    price = card["price"]["price"]
    pe = x.get("price") or {}
    L = ["", "## 8. Ownership, price levels and reference values", "",
         "| Metric | Value |", "|---|---|",
         f"| 200-day average close | {_vs_price(pe.get('sma200'), price)} |",
         f"| 3-year median close | {_vs_price(pe.get('median_close_3y'), price)} |"]
    o = x.get("ownership") or {}
    if o.get("error"):
        L.append(f"| Shareholding | {o['error']} |")
    elif o:
        L += [f"| Shareholding as of | {o['as_of']} (change vs {o.get('compare_1y') or '—'}) |",
              (f"| Promoter & promoter group | none (no promoter group) |" if o.get("promoter") == 0 else
               f"| Promoter & promoter group | {_pct_plain(o.get('promoter'))} ({_pp(o.get('promoter_chg_1y'))}; 3 y {_pp(o.get('promoter_chg_3y'))}) |"),
              f"| Promoter shares pledged (% of promoter shares) | {_pct_plain(o.get('pledged_pct_of_promoter_shares'))} |",
              f"| FII / FPI (foreign institutions) | {_pct_plain(o.get('fii'))} ({_pp(o.get('fii_chg_1y'))}) |",
              f"| DII (domestic institutions) | {_pct_plain(o.get('dii'))} ({_pp(o.get('dii_chg_1y'))}) |",
              f"| … of which mutual funds | {_pct_plain(o.get('mutual_funds'))} |",
              f"| Other public (individuals, corporates, others) | {_pct_plain(o.get('other_public'))} |"]
    L += ["", "| Metric | Standalone | Consolidated |", "|---|---|---|"]
    bx = x.get("bases") or {}
    s, c = bx.get("standalone") or {}, bx.get("consolidated") or {}
    row = lambda name, fn: L.append(f"| {name} | {fn(s) if s else '—'} | {fn(c) if c else '—'} |")
    row("Operating margin TTM = (profit before tax + interest) ÷ revenue (a year ago)",
        lambda b: f"{_p(b.get('op_margin_ttm'))} ({_p(b.get('op_margin_ttm_1y_ago'))})")
    row("Price at own median P/E (TTM EPS × median P/E)", lambda b: _vs_price(b.get("price_at_median_pe"), price))
    row("Price at own median P/S", lambda b: _vs_price(b.get("price_at_median_ps"), price))
    row("Price at median P/B (balance-sheet dates)",
        lambda b: f"{_vs_price(b.get('price_at_median_pb'), price)} ({b.get('pb_dates', 0)} dates)")
    row("DCF value if EPS grows at its 5y rate (capped 20%) for 10 y, then 5%, at 12%",
        lambda b: f"{_vs_price(b.get('dcf_value_at_delivered_growth'), price)} (g {_p(b.get('dcf_growth_used'))})")
    L += ["", "Reference values answer 'what if' questions under the stated assumption; they are not targets.", "", "---",
          "Built only from the files in the data folder. Research only, not investment advice: no fair-value number, no buy/sell call."]
    return "\n".join(L)


def extra_compare_rows(cards: list[dict], basis: str = "consolidated") -> list[tuple[str, str, list[str]]]:
    other = "standalone" if basis == "consolidated" else "consolidated"
    rows = []

    def add(section, metric, fn, per_basis=False):
        vals = []
        for k in cards:
            x = k.get("extra") or {}
            b = basis if (x.get("bases") or {}).get(basis) else other
            try:
                v = fn(k, x, (x.get("bases") or {}).get(b) or {}, x.get("ownership") or {})
            except Exception:
                v = "—"
            vals.append(v + ({"standalone": "ˢ", "consolidated": "ᶜ"}[b] if per_basis and b != basis and v != "—" else ""))
        rows.append((section, metric, vals))

    pr = lambda k: k["price"]["price"]
    P = "1. Price & returns"
    add(P, "200-day average close", lambda k, x, b, o: _vs_price((x.get("price") or {}).get("sma200"), pr(k)))
    add(P, "3-year median close", lambda k, x, b, o: _vs_price((x.get("price") or {}).get("median_close_3y"), pr(k)))
    G = "2. Size & growth"
    add(G, "Operating margin TTM = (PBT + interest) ÷ revenue (a year ago)",
        lambda k, x, b, o: f"{_p(b.get('op_margin_ttm'))} ({_p(b.get('op_margin_ttm_1y_ago'))})", True)
    V = "3. Valuation"
    add(V, "Price at own median P/E", lambda k, x, b, o: _vs_price(b.get("price_at_median_pe"), pr(k)), True)
    add(V, "Price at own median P/S", lambda k, x, b, o: _vs_price(b.get("price_at_median_ps"), pr(k)), True)
    add(V, "Price at median P/B (n dates)",
        lambda k, x, b, o: f"{_vs_price(b.get('price_at_median_pb'), pr(k))} ({b.get('pb_dates', 0)})" if b.get("price_at_median_pb") else "—", True)
    add(V, "DCF value at delivered 5y EPS growth (cap 20%, 12%)",
        lambda k, x, b, o: _vs_price(b.get("dcf_value_at_delivered_growth"), pr(k)), True)
    O = "4b. Ownership"
    add(O, "Shareholding quarter", lambda k, x, b, o: o.get("as_of") or o.get("error", "—"))
    add(O, "Promoter % (1 y change)", lambda k, x, b, o: "none (no promoter group)" if o.get("promoter") == 0 else
        (f"{_pct_plain(o.get('promoter'))} ({_pp(o.get('promoter_chg_1y'))})" if o.get("promoter") is not None else "—"))
    add(O, "Promoter shares pledged (% of promoter shares)",
        lambda k, x, b, o: "n/a" if o.get("promoter") == 0 else _pct_plain(o.get("pledged_pct_of_promoter_shares")))
    add(O, "FII / FPI % (1 y change)", lambda k, x, b, o: f"{_pct_plain(o.get('fii'))} ({_pp(o.get('fii_chg_1y'))})" if o.get("fii") is not None else "—")
    add(O, "DII % (1 y change)", lambda k, x, b, o: f"{_pct_plain(o.get('dii'))} ({_pp(o.get('dii_chg_1y'))})" if o.get("dii") is not None else "—")
    add(O, "… of which mutual funds %", lambda k, x, b, o: _pct_plain(o.get("mutual_funds")))
    add(O, "Other public %", lambda k, x, b, o: _pct_plain(o.get("other_public")))
    return rows
