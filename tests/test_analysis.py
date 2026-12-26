"""The calculations: reverse DCF, trailing twelve months, filing-error correction, investor checklists."""
import numpy as np
import pandas as pd
import pytest

from india_stock_card import analysis as A


def test_implied_growth_round_trip():
    v = A.value_from_growth(10.0, 0.08, 0.12)
    assert A.implied_growth(v, 10.0, 0.12) == pytest.approx(0.08, abs=1e-6)


def test_implied_growth_none_for_losses():
    assert A.implied_growth(100, -2.0, 0.12) is None and A.implied_growth(100, 0, 0.12) is None


def test_higher_price_implies_higher_growth():
    assert A.implied_growth(300, 10, 0.12) > A.implied_growth(150, 10, 0.12)


def test_percentile_rank():
    h = pd.Series(range(1, 101))
    assert A.percentile_rank(h, 10) == 10 and A.percentile_rank(h, 100) == 100
    assert A.percentile_rank(pd.Series([1, 2, 3]), 2) is None          # too little history


def test_cagr():
    assert A.cagr(100, 121, 2) == pytest.approx(0.10)
    assert A.cagr(-5, 10, 3) is None


def _quarters(vals):
    qe = pd.to_datetime(["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31"])
    pub = pd.to_datetime(["2025-05-10", "2025-08-10", "2025-11-10", "2026-02-10", "2026-05-10"])
    return pd.DataFrame({"quarter_end": qe, "q": [x.year * 4 + (x.month - 1) // 3 for x in qe], "published": pub, "v": vals})


def test_ttm_uses_only_published_quarters():
    q = _quarters([1, 2, 3, 4, 5])
    assert A.ttm_asof(q, "v", "2026-03-01") == 10                      # the March quarter is not out yet
    assert A.ttm_asof(q, "v", "2026-05-11") == 14


def test_ttm_requires_four_consecutive_quarters():
    assert A.ttm_asof(_quarters([1, 2, np.nan, 4, 5]), "v", "2026-05-11") is None


def test_single_wrong_eps_is_corrected():
    q = pd.DataFrame({"quarter_end": pd.date_range("2025-06-30", periods=6, freq=pd.offsets.QuarterEnd()),
                      "net_profit_lakh": [900, 7500, 15000, 17000, 5000, 9500.0], "eps_basic": [0.30, 2.50, 5.00, 9.90, 1.67, 3.17]})
    q["eps_adj"] = q.eps_basic
    fixed, notes = A._fix_eps_outliers(q)
    assert fixed.eps_adj[3] == pytest.approx(5.67, abs=0.05) and len(notes) == 1 and fixed.eps_adj[5] == 3.17


def test_steady_minority_interest_ratio_not_corrected():
    q = pd.DataFrame({"quarter_end": pd.date_range("2024-06-30", periods=8, freq=pd.offsets.QuarterEnd()),
                      "net_profit_lakh": [100.0] * 8, "eps_basic": [0.6] * 8})
    q["eps_adj"] = q.eps_basic
    assert A._fix_eps_outliers(q)[1] == []


def _card(fmt="company", sector="Industrials"):
    bal = {"format": fmt, "bvps": 50.0, "pb": 2.0, "roe": 0.2, "roce": 0.18, "roa": None, "debt_equity": 0.3, "current_ratio": 2.5,
           "lt_debt_vs_net_current_assets": 0.5, "net_current_assets_cr": 100.0, "cash_conversion": 1.0, "cash_conversion_fy": "FY26",
           "returns_history": [{"roe": 0.2}, {"roe": 0.16}], "net_debt_cr": -10.0, "market_cap_cr": 1000.0, "fcf_yield": 0.07, "cf_period": "FY26"}
    f = {"ttm_eps": 10.0, "pe": 10.0, "pe_normalised": None, "eps_cagr_5y": 0.12, "ttm_revenue_cr": 5000.0, "loss_quarters_5y": 0,
         "np_up_yoy_quarters_5y": "16/20", "balance": bal, "fy_table_all": [{"eps": e} for e in (4, 5, 5, 6, 7, 7, 8, 9, 10, 10)]}
    return {"price": {"price": 100.0}, "sector": sector, "bases": {"standalone": f, "consolidated": None},
            "dividends": {"yield": 0.02, "years_paid_streak": 6}}


def test_graham_number_and_peg():
    v = A.investor_views(_card(), "standalone")
    assert v["graham_number"] == pytest.approx((22.5 * 10 * 50) ** 0.5)
    assert v["peg"] == pytest.approx(10 / 12) and v["dividend_adjusted_peg"] == pytest.approx((12 + 2) / 10)
    assert v["graham_score"].endswith("/8") and v["buffett_score"] == "8/8"


def test_bond_yield_is_used():
    low, high = (A.investor_views(_card(), "standalone", y) for y in (0.065, 0.12))
    assert low["graham_formula"] > high["graham_formula"] and high["buffett_score"] == "6/8"


def test_lender_skips_balance_sheet_rules():
    v = A.investor_views(_card(fmt="lender"), "standalone")
    assert v["graham"]["Current ratio ≥ 2"][0] is None and v["buffett"]["Low debt: debt/equity ≤ 0.5"][0] is None


@pytest.mark.parametrize("sector,cyclical", [("Energy", True), ("Metals & Mining", True), ("Industrials", False), (None, False)])
def test_cyclical_sectors_under_both_naming_styles(sector, cyclical):
    v = A.investor_views(_card(sector=sector), "standalone")
    assert ("cyclical" in v["lynch"]["Category (5-y EPS CAGR)"]) is cyclical


def test_missing_basis_returns_none():
    assert A.investor_views(_card(), "consolidated") is None


def test_short_history_is_not_a_failure():
    c = _card()
    c["bases"]["standalone"].update(fy_table_all=[{"eps": 8.5}], np_up_yoy_quarters_5y="2/2", eps_cagr_5y=None)
    v = A.investor_views(c, "standalone")
    assert v["graham"]["P/E ≤ 15 (on 3-year average EPS)"][0] is None
    assert [x for k, x in v["buffett"].items() if k.startswith("Consistent")][0][0] is None
    assert v["dividend_adjusted_peg"] is None
