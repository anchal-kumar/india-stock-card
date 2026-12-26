"""Read a quarterly-results XBRL file (the XML an Indian listed company files with the stock exchanges).

Some filings hold only cumulative figures (6, 9 or 12 months). `quarter_figures` turns them into a 3-month
quarter, and recognises the opposite mistake: a 6-month span declared on genuinely quarterly numbers.
"""
from __future__ import annotations

import math
import re
from datetime import datetime

_CONTEXT = re.compile(r'<xbrli:context\s+id="([^"]+)">(.*?)</xbrli:context>', re.S)
_FACT = re.compile(r'<[A-Za-z0-9\-]+:([A-Za-z0-9]+)\b[^>]*contextRef="([^"]+)"[^>]*>([^<]+)<')

NET_PROFIT = ("ProfitLossForPeriod", "ProfitLossForThePeriod")
EPS = ("BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations", "BasicEarningsPerShareBeforeExtraordinaryItems",
       "BasicEarningsLossPerShareFromContinuingOperations")
REVENUE = ("RevenueFromOperations", "Income", "TotalIncome")
# Insurers use other formats: general (PremiumEarned), life (NetPremiumIncome), Ind AS 117 (InsuranceRevenue).
INSURER_REVENUE = ("InsuranceRevenue", "PremiumEarned", "NetPremiumIncome")
INSURER_PROFIT = ("ProfitLossForPeriod", "ProfitLossAfterTaxAndExtraordinaryItems", "ProfitLossAfterTax")
CAPEX = ("PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
         "PurchaseOfIntangibleAssetsClassifiedAsInvestingActivities",
         "PurchaseOfIntangibleAssetsUnderDevelopment",          # oil & gas companies file exploration here
         "PurchaseOfInvestmentPropertyClassifiedAsInvestingActivities")
FIGURES = ("revenue_lakh", "net_profit_lakh", "eps_basic", "core_pbt_lakh", "pbt_lakh", "finance_cost_lakh")


class XbrlError(ValueError):
    """The file is not a results statement, or has no figures for the quarter asked for."""


def _num(s):
    try:
        return float(s.strip().replace(",", ""))
    except ValueError:
        return None


def _first(d: dict, keys):
    return next((d[k] for k in keys if d.get(k) is not None), None)


def _sum(d: dict, keys):
    vals = [d[k] for k in keys if d.get(k) is not None]
    return float(sum(vals)) if vals else None


def _lakh(v):
    return None if v is None else v / 1e5


def _crore(v):
    return None if v is None else v / 1e7


def _periods(xml: str):
    spans, instants = [], {}
    for cid, body in _CONTEXT.findall(xml):
        if "explicitMember" in body or "typedMember" in body:          # a segment or category, not the company
            continue
        get = lambda tag: (re.search(rf"<xbrli:{tag}>([^<]+)</xbrli:{tag}>", body) or [None, ""])[1].strip()
        if get("instant"):
            instants[cid] = get("instant")
        elif get("startDate") and get("endDate"):
            start, end = (datetime.strptime(get(t), "%Y-%m-%d") for t in ("startDate", "endDate"))
            spans.append((cid, f"{end:%Y-%m-%d}", (end - start).days))
    return spans, instants


def latest_quarter(xml: str) -> str:
    """The latest period end in the file: the quarter it was filed for."""
    spans, _ = _periods(xml)
    if not spans:
        raise XbrlError("not a results XBRL file: it has no reporting periods")
    return max(end for _, end, _ in spans)


def _core_pbt(it: dict):
    """Profit before exceptional items and tax. Only a figure that was reported is used, never one we adjusted."""
    if "ProfitLossFromOrdinaryActivitiesBeforeTax" in it:              # bank format
        op, prov = it.get("OperatingProfitBeforeProvisionAndContingencies"), it.get("ProvisionsOtherThanTaxAndContingencies")
        if op is not None and prov is not None:
            return op - prov
        return None if it.get("ExceptionalItems") else it["ProfitLossFromOrdinaryActivitiesBeforeTax"]
    if it.get("ProfitBeforeExceptionalItemsAndTax") is not None:
        return it["ProfitBeforeExceptionalItemsAndTax"]
    return None if it.get("ExceptionalItemsBeforeTax", it.get("ExceptionalItems")) else it.get("ProfitBeforeTax")


def _figures(it: dict) -> dict:
    """The quarter's figures from its reported items (rupees)."""
    revenue, profit = _first(it, REVENUE), _first(it, NET_PROFIT)
    tags = ["std", "std"]
    if any(t in it for t in INSURER_REVENUE):                          # only what the standard format lacks
        if revenue is None:
            tags[0] = next(t for t in INSURER_REVENUE if t in it)
            revenue = it[tags[0]]
        if profit is None:
            tags[1] = next((t for t in INSURER_PROFIT if t in it), "std")
            profit = it.get(tags[1])
    paid_up, face = it.get("PaidUpValueOfEquityShareCapital"), it.get("FaceValueOfEquityShareCapital")
    return {"accounting": "std" if tags == ["std", "std"] else "/".join(tags),
            "figures": {"revenue_lakh": _lakh(revenue), "net_profit_lakh": _lakh(profit), "eps_basic": _first(it, EPS),
                        "core_pbt_lakh": _lakh(_core_pbt(it)),
                        "pbt_lakh": _lakh(it.get("ProfitBeforeTax", it.get("ProfitLossFromOrdinaryActivitiesBeforeTax"))),
                        "finance_cost_lakh": _lakh(it.get("FinanceCosts"))},
            "owners_np_lakh": _lakh(it.get("ProfitOrLossAttributableToOwnersOfParent")),
            "shares": paid_up / face if paid_up and face else None}


def _cash_flow(cum: dict, days: int | None) -> dict | None:
    ocf = cum.get("CashFlowsFromUsedInOperatingActivities")
    if not days or days < 150 or ocf is None:
        return None
    return {"months": round(days / 30.4), "ocf_cr": _crore(ocf), "capex_cr": _crore(_sum(cum, CAPEX))}


def _balance_sheet(date: str, b: dict) -> dict:
    fmt = "bank" if "Advances" in b else ("lender" if "CurrentAssets" not in b else "company")
    if fmt == "bank":
        total = owners = _sum(b, ("Capital", "ReservesAndSurplus"))
        debt = _sum(b, ("Borrowings",))
        cash = _sum(b, ("CashAndBalancesWithReserveBankOfIndia", "BalancesWithBanksAndMoneyAtCallAndShortNotice"))
    else:
        total = b.get("Equity")
        owners = b.get("EquityAttributableToOwnersOfParent", total)
        debt = _sum(b, ("BorrowingsNoncurrent", "BorrowingsCurrent") if fmt == "company"
                    else ("Borrowings", "DebtSecurities", "SubordinatedLiabilities"))
        cash = _sum(b, ("CashAndCashEquivalents", "BankBalanceOtherThanCashAndCashEquivalents"))
    if debt is None and fmt == "company":
        debt = 0.0
    return {"date": date, "format": fmt, "equity_owners_cr": _crore(owners), "equity_total_cr": _crore(total),
            "debt_cr": _crore(debt), "cash_cr": _crore(cash),
            "lt_debt_cr": _crore(b.get("BorrowingsNoncurrent")) if fmt == "company" else None,
            "current_assets_cr": _crore(b.get("CurrentAssets")), "current_liabilities_cr": _crore(b.get("CurrentLiabilities")),
            "total_assets_cr": _crore(b.get("Assets"))}


def parse(xml: str, quarter_end: str | None = None) -> dict:
    """Figures of the period ending at quarter_end (default: the latest in the file). XBRL amounts are rupees."""
    quarter_end = quarter_end or latest_quarter(xml)
    spans, instants = _periods(xml)
    mine = [(cid, days) for cid, end, days in spans if end == quarter_end]
    if not mine:
        raise XbrlError(f"the file has no figures for the quarter ending {quarter_end}")
    quarterly = [s for s in mine if 80 <= s[1] <= 100]
    longer = [s for s in mine if s not in quarterly]
    longest = max(longer, key=lambda s: s[1]) if longer else None
    # no 3-month column: "OneD" is the usual id of the current period, else the shortest span
    used = quarterly or [min(longer, key=lambda s: (s[0] != "OneD", s[1]))]

    facts = {}
    for tag, ctx, val in _FACT.findall(xml):
        v = _num(val)
        if v is not None:
            facts.setdefault(ctx, {}).setdefault(tag, v)
    it = {}
    for cid, _ in used:
        for tag, v in facts.get(cid, {}).items():
            it.setdefault(tag, v)
    if not it:
        raise XbrlError(f"the file has no figures for the quarter ending {quarter_end}")

    cum = facts.get(longest[0], {}) if longest else {}
    return {
        "quarter_end": quarter_end, "period_days": used[0][1], **_figures(it),
        "full_year_eps": _first(cum, (EPS[0], EPS[2])) if longest and longest[1] >= 360 else None,
        "cumulative_days": longest[1] if longest else None,
        "cumulative_revenue_lakh": _lakh(cum.get("RevenueFromOperations")),
        # a comparative column often carries only a few items: skip those
        "balance_sheets": [_balance_sheet(d, facts[c]) for c, d in instants.items() if len(facts.get(c, {})) >= 8],
        "cash_flow": _cash_flow(cum, longest[1] if longest else None),
    }


# ── cumulative filings -> one quarter ────────────────────────────────────────

def _shift(qe: str, quarters: int) -> str:
    n = int(qe[:4]) * 4 + int(qe[5:7]) // 3 - 1 + quarters
    m = n % 4 * 3 + 3
    return f"{n // 4}-{m:02d}-{30 if m in (6, 9) else 31}"


def _next_filing_test(fund, qe, k, v, earlier):
    """The next filing usually shows a (k+1)-quarter total beside its own quarter; the difference is the true
    k-quarter total. True: the filed value v was cumulative. False: it was one quarter. None: unclear."""
    n = fund.get(_shift(qe, 1), {})
    cum, cdays, pdays = n.get("cumulative_revenue_lakh"), n.get("cumulative_days"), n.get("period_days")
    if not cum or not cdays or not pdays or not 80 <= pdays <= 100 or round(cdays / 91.3) != k + 1:
        return None
    qn = n["figures"].get("revenue_lakh")
    if not qn or qn <= 0 or cum - qn <= 0:
        return None
    as_cum, as_q = abs(math.log((cum - qn) / v)), abs(math.log((cum - qn) / (v + earlier)))
    return None if min(as_cum, as_q) > 0.03 else as_cum < as_q


def quarter_figures(fund: dict, qe: str, depth: int = 0) -> tuple[dict, str]:
    """3-month figures of quarter `qe` and a note (empty for a normal filing). `fund` is {quarter end: filing}.

    Both readings of a longer span are tested, first against the next filing's cumulative total, then against the
    same quarter last year (which cancels seasonality), and last against the earlier quarters. Figures are None
    when the quarter cannot be worked out: a blank is safe, a wrong number is not."""
    blank = dict.fromkeys(FIGURES)
    f = fund.get(qe)
    if not f:
        return blank, ""
    raw, days = {**blank, **f["figures"]}, f.get("period_days")
    k = max(1, round(days / 91.3)) if days else 1
    if k == 1 or depth > 3:
        return raw, ""
    earlier_q = [_shift(qe, -i) for i in range(1, k)]
    prev = [quarter_figures(fund, q, depth + 1)[0] for q in earlier_q]
    revs = [p["revenue_lakh"] for p in prev]
    v = raw["revenue_lakh"]
    last_year = quarter_figures(fund, _shift(qe, -4), depth + 1)[0]["revenue_lakh"]
    if v is None or any(r is None or r <= 0 for r in revs):
        if v and v > 0 and last_year and last_year > 0 and abs(math.log(v / last_year)) < abs(math.log(v / (k * last_year))):
            return raw, f"{k}-quarter span declared, but the figures look quarterly (vs same quarter last year): used as filed"
        return blank, f"cumulative {k}-quarter filing, earlier quarters missing: not derivable"
    if any(fund[q].get("accounting") != f.get("accounting") for q in earlier_q):
        return blank, f"cumulative {k}-quarter filing, earlier quarters in another accounting format: not derivable"
    derived = {}
    for key in FIGURES:
        vals = [raw[key]] + [p[key] for p in prev]
        derived[key] = None if any(x is None for x in vals) else vals[0] - sum(vals[1:])
    d = derived["revenue_lakh"]
    if d <= 0:
        return raw, f"{k}-quarter span declared, but the derived quarter would be zero or negative: used as filed"
    cumulative, test = _next_filing_test(fund, qe, k, v, sum(revs)), "next filing's cumulative total"
    if cumulative is None:
        if last_year and last_year > 0:
            cumulative, test = abs(math.log(d / last_year)) < abs(math.log(v / last_year)), "vs same quarter last year"
        else:
            cumulative, test = v >= sum(revs) / len(revs) * (1 + k) / 2, "vs earlier quarters"
    if cumulative:
        return derived, f"derived from a {k}-quarter cumulative filing ({test})"
    return raw, f"{k}-quarter span declared, but the figures look quarterly ({test}): used as filed"
