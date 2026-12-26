"""Results XBRL: parsing (hand-written file) and cumulative filings."""
import pytest

from india_stock_card import xbrl
from india_stock_card.cli import main
from india_stock_card.store import Store


def _filing(rev, profit, days=91, **more):
    return {"period_days": days, "accounting": "std", "figures": {"revenue_lakh": rev, "net_profit_lakh": profit, "eps_basic": profit / 10}, **more}


def _q(filings, qe):
    fig, note = xbrl.quarter_figures(filings, qe)
    return fig["revenue_lakh"], fig["net_profit_lakh"], note


def test_half_year_filing_is_converted_to_a_quarter():
    r, p, note = _q({"2026-06-30": _filing(100.0, 10.0), "2026-09-30": _filing(210.0, 25.0, 182)}, "2026-09-30")
    assert (r, p) == (110, 15) and note.startswith("derived")


def test_full_year_filing_is_converted_to_q4():
    f = {q: _filing(100.0, 10.0) for q in ("2025-06-30", "2025-09-30", "2025-12-31")}
    r, p, _ = _q({**f, "2026-03-31": _filing(420.0, 46.0, 364)}, "2026-03-31")
    assert (r, p) == (120, 16)


def test_misdated_quarterly_figures_are_kept():
    f = {"2025-09-30": _filing(100.0, 10.0), "2026-06-30": _filing(100.0, 10.0), "2026-09-30": _filing(104.0, 11.0, 182)}
    r, _, note = _q(f, "2026-09-30")
    assert r == 104 and "used as filed" in note
    del f["2025-09-30"]
    r, _, note = _q(f, "2026-09-30")
    assert r == 104 and "earlier quarters" in note


def test_seasonal_half_year_is_still_derived():
    r, _, note = _q({"2024-09-30": _filing(420.0, -10.0), "2025-06-30": _filing(850.0, 15.0), "2025-09-30": _filing(1255.0, -10.0, 182)}, "2025-09-30")
    assert r == 405 and "same quarter last year" in note


def test_cumulative_without_earlier_quarter_is_blank():
    r, p, note = _q({"2026-09-30": _filing(210.0, 25.0, 182)}, "2026-09-30")
    assert r is None and p is None and "not derivable" in note


def test_next_filing_settles_it():
    # lumpy revenue: against last year the 6-month figure looks quarterly, but the next filing proves otherwise
    f = {"2024-09-30": _filing(11000.0, 10.0), "2025-06-30": _filing(5200.0, 5.0), "2025-09-30": _filing(11300.0, 12.0, 182),
         "2025-12-31": _filing(6200.0, 6.0, cumulative_days=274, cumulative_revenue_lakh=17500.0)}
    r, _, note = _q(f, "2025-09-30")
    assert r == pytest.approx(6100.0) and "next filing" in note
    f = {"2025-06-30": _filing(100.0, 10.0), "2025-09-30": _filing(104.0, 11.0, 182),
         "2025-12-31": _filing(100.0, 10.0, cumulative_days=274, cumulative_revenue_lakh=304.0)}
    r, _, note = _q(f, "2025-09-30")
    assert r == 104 and "next filing" in note


def test_other_accounting_format_is_never_subtracted():
    f = {"2026-06-30": {**_filing(100.0, 10.0), "accounting": "PremiumEarned/ProfitLossAfterTax"}, "2026-09-30": _filing(210.0, 25.0, 182)}
    assert _q(f, "2026-09-30")[0] is None


XML = """<?xml version="1.0"?><xbrli:xbrl xmlns:xbrli="x" xmlns:in="y">
<xbrli:context id="OneD"><xbrli:period><xbrli:startDate>2026-07-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context>
<xbrli:context id="FourD"><xbrli:period><xbrli:startDate>2026-04-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context>
<xbrli:context id="OneI"><xbrli:period><xbrli:instant>2026-09-30</xbrli:instant></xbrli:period></xbrli:context>
<xbrli:context id="Seg"><xbrli:scenario><xbrldi:explicitMember>A</xbrldi:explicitMember></xbrli:scenario><xbrli:period><xbrli:startDate>2026-07-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context>
""" + "\n".join(f'<in:{t} contextRef="{c}" unitRef="INR" decimals="0">{v}</in:{t}>' for c, t, v in [
    ("Seg", "RevenueFromOperations", 1), ("OneD", "RevenueFromOperations", 5_000_000_000), ("OneD", "ProfitBeforeTax", 1_000_000_000),
    ("OneD", "FinanceCosts", 50_000_000), ("OneD", "ProfitLossForPeriod", 750_000_000), ("OneD", "BasicEarningsLossPerShareFromContinuingOperations", 7.5),
    ("OneD", "PaidUpValueOfEquityShareCapital", 200_000_000), ("OneD", "FaceValueOfEquityShareCapital", 2),
    ("FourD", "RevenueFromOperations", 9_000_000_000), ("FourD", "CashFlowsFromUsedInOperatingActivities", 1_200_000_000),
    ("FourD", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities", 300_000_000),
    ("OneI", "Equity", 8_000_000_000), ("OneI", "CurrentAssets", 5_000_000_000), ("OneI", "CurrentLiabilities", 2_000_000_000),
    ("OneI", "Assets", 12_000_000_000), ("OneI", "BorrowingsNoncurrent", 1_000_000_000), ("OneI", "BorrowingsCurrent", 500_000_000),
    ("OneI", "CashAndCashEquivalents", 400_000_000), ("OneI", "Inventories", 900_000_000)]) + "</xbrli:xbrl>"


def test_parse():
    f = xbrl.parse(XML)
    assert f["quarter_end"] == "2026-09-30" and f["period_days"] == 91
    assert f["figures"]["revenue_lakh"] == 50_000 and f["figures"]["net_profit_lakh"] == 7_500 and f["figures"]["eps_basic"] == 7.5
    assert f["figures"]["core_pbt_lakh"] == 10_000 and f["shares"] == 1e8 and f["cumulative_revenue_lakh"] == 90_000
    b = f["balance_sheets"][0]
    assert (b["format"], b["equity_owners_cr"], b["debt_cr"], b["cash_cr"]) == ("company", 800, 150, 40)
    assert f["cash_flow"] == {"months": 6, "ocf_cr": 120, "capex_cr": 30}


def test_parse_refuses_other_files():
    with pytest.raises(xbrl.XbrlError):
        xbrl.parse("<html>Not found</html>")
    with pytest.raises(xbrl.XbrlError):
        xbrl.parse(XML, "2025-09-30")


def test_import_command(tmp_path, capsys):
    (tmp_path / "f.xml").write_text(XML)
    cmd = ["import-xbrl", "TESTCO", str(tmp_path / "f.xml"), "--basis", "standalone", "--data", str(tmp_path / "d"), "--published"]
    assert main(cmd + ["2026-10-20"]) == 0 and "Rs 500 crore" in capsys.readouterr().out
    assert main(cmd + ["2026-10-20"]) == 1                             # never overwritten by accident
    assert main(cmd + ["2026-08-01", "--replace"]) == 1                # published before the quarter ended
    assert main(["import-xbrl", "../x", *cmd[2:], "2026-10-20"]) == 1  # must stay inside the data folder
    s = Store(tmp_path / "d")
    q = s.quarters("TESTCO", "standalone").iloc[0]
    assert q.revenue_lakh == 50_000 and str(q.published.date()) == "2026-10-20"
    assert s.balance_sheets("TESTCO", "standalone").debt_cr[0] == 150 and s.cash_flows("TESTCO", "standalone").ocf_cr[0] == 120
