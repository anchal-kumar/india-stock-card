"""Data files, splits, and whole cards built from the made-up companies."""
import re
import shutil

import pandas as pd
import pytest

from india_stock_card import report
from india_stock_card.analysis import build_card
from india_stock_card.cli import main, make_cards
from india_stock_card.store import DataError, Store, dividend_amount, price_factor


@pytest.mark.parametrize("subject,amount", [
    ("Dividend - Rs 6.75 Per Share /Special Dividend - Rs 2.75 Per Share", 9.5), ("Interim Dividend - Rs  6 Per Share", 6.0),
    ("Dividend - Re 1 Per Share", 1.0), ("Interim Dividend - Rs 0..30 Per Share", 0.3),
    ("Annual General Meeting/Dividend Rs - 1.50 Per Share", 1.5), ("Dividend - 2.50 Per Share", 2.5), ("Demerger", None), ("Dividend", None)])
def test_dividend_amount(subject, amount):
    assert dividend_amount(subject) == amount


@pytest.mark.parametrize("subject,factor", [
    ("Bonus 1:1", 0.5), ("Bonus 2:1", 1 / 3), ("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Re 1/- Per Share", 0.1),
    ("Consolidation - From Rs 1/- To Rs 10/-", 10), ("Dividend - Rs 5 Per Share", None), ("Rights 1:15 @ Premium Rs 1247", None)])
def test_price_factor(subject, factor):
    got = price_factor(subject)
    assert got is None if factor is None else got == pytest.approx(factor)


def _tiny(tmp_path, actions):
    d = tmp_path / "T"
    d.mkdir()
    (d / "prices.csv").write_text("date,close\n2026-01-01,100\n2026-01-02,102\n2026-01-05,51\n")
    (d / "actions.csv").write_text("ex_date,subject\n" + actions)
    return Store(tmp_path)


def test_prices_and_dividends_are_adjusted_for_a_bonus(tmp_path):
    s = _tiny(tmp_path, "2026-01-02,Dividend - Rs 4 Per Share\n2026-01-05,Bonus 1:1\n")
    assert list(s.prices("T")) == [50, 51, 51]
    assert s.split_factor_after("T", "2026-01-02") == 0.5 and s.split_factor_after("T", "2026-01-05") == 1.0
    assert s.dividends("T").dps_adj[0] == 2


def test_announced_future_split_changes_nothing_yet(tmp_path):
    s = _tiny(tmp_path, "2026-02-01,Bonus 1:1\n")
    assert s.split_factor_after("T", "2026-01-01") == 1.0 and list(s.prices("T")) == [100, 102, 51]


def test_unusable_files_are_explained(tmp_path):
    with pytest.raises(DataError, match="no price file"):
        Store(tmp_path).prices("NONE")
    with pytest.raises(DataError, match="valid symbol"):
        Store(tmp_path).prices("..")
    d = tmp_path / "T"
    d.mkdir()
    (d / "prices.csv").write_text("date,close\n01-02-2026,100\n")
    with pytest.raises(DataError, match="dates like"):
        Store(tmp_path).prices("T")
    (d / "prices.csv").write_text('date,close\n2026-01-02,"1,100"\n')
    with pytest.raises(DataError, match="plain numbers"):
        Store(tmp_path).prices("T")


def test_older_accounting_format_is_left_out(demo_folder, tmp_path):
    shutil.copytree(demo_folder / "NEWCO", tmp_path / "NEWCO")
    p = tmp_path / "NEWCO" / "results_standalone.csv"
    r = pd.read_csv(p)
    r["accounting_basis"] = ["old"] * 5 + ["new"] * (len(r) - 5)
    r.to_csv(p, index=False)
    f = build_card(Store(tmp_path), "NEWCO")
    assert f["bases"]["standalone"]["ttm_revenue_cr"] is None and any("another accounting format" in x for x in f["flags"])


def test_card_agrees_with_the_input_files(store, demo_folder):
    c = build_card(store, "SAMPLECO")
    f = c["bases"]["consolidated"]
    r = pd.read_csv(demo_folder / "SAMPLECO" / "results_consolidated.csv").tail(4)
    price = pd.read_csv(demo_folder / "SAMPLECO" / "prices.csv").close.iloc[-1]
    assert f["ttm_revenue_cr"] == pytest.approx(r.revenue_cr.sum()) and f["ttm_eps"] == pytest.approx(r.eps.sum())
    assert c["price"]["price"] == price and f["pe"] == pytest.approx(price / r.eps.sum())
    assert f["pe_normalised"] > f["pe"] and any("2025-12-31" in x for x in c["flags"])      # the one-off quarter is caught
    assert c["peers"]["n_peers"] == 4


def test_other_company_types(store):
    bank, demerged, new = (build_card(store, s) for s in ("DEMOBANK", "SPLITOFF", "NEWCO"))
    assert bank["bases"]["standalone"]["balance"]["format"] == "bank" and bank["bases"]["standalone"]["balance"]["roce"] is None
    assert demerged["structural_event"]["date"] == "2025-03-20"
    assert demerged["bases"]["standalone"]["pe_history_full"]["months"] > demerged["bases"]["standalone"]["pe_history"]["months"]
    assert any(x.startswith("Short history") for x in new["flags"]) and new["bases"]["standalone"]["eps_cagr_5y"] is None


def test_prices_alone_are_enough(demo_folder, tmp_path):
    (tmp_path / "X").mkdir()
    shutil.copy(demo_folder / "SAMPLECO" / "prices.csv", tmp_path / "X")
    cards, failed = make_cards(Store(tmp_path), ["X"], tmp_path / "out")
    assert not failed and "not filed" in (tmp_path / "out" / "X.md").read_text(encoding="utf-8")


def test_broken_peer_does_not_stop_a_card(demo_folder, tmp_path):
    shutil.copytree(demo_folder, tmp_path / "d")
    (tmp_path / "d" / "PEERONE" / "results_standalone.csv").write_text("nonsense\n1\n")
    assert build_card(Store(tmp_path / "d"), "SAMPLECO")["peers"]["n_peers"] == 3


def test_cards_and_comparison(store, tmp_path):
    symbols = ["SAMPLECO", "DEMOBANK", "SPLITOFF"]
    cards, failed = make_cards(store, symbols + ["MISSING"], tmp_path)
    assert list(failed) == ["MISSING"] and len(cards) == 3
    md = report.render_compare(cards)
    assert "| Metric | SAMPLECO | DEMOBANK | SPLITOFF |" in md
    sections = [s for s, _, _ in report._all_rows(cards, "consolidated")]
    assert sections == sorted(sections)
    rows = report.compare_csv(cards).splitlines()
    assert rows[0] == "Section,Metric,SAMPLECO,DEMOBANK,SPLITOFF"
    text = (tmp_path / "SAMPLECO.md").read_text(encoding="utf-8")
    assert not re.search(r"\bnan\b|\bNone\b", text) and text.rstrip().endswith("no buy/sell call.")


def test_demo_command_never_writes_into_a_used_folder(tmp_path):
    args = ["demo", "--data", str(tmp_path / "d"), "--out", str(tmp_path / "c")]
    assert main(args) == 0 and main(args) == 1


def test_card_command_reports_failure(demo_folder, tmp_path, capsys):
    assert main(["card", "SAMPLECO", "NOPE", "--data", str(demo_folder), "--out", str(tmp_path), "--quiet"]) == 1
    assert "NOPE" in capsys.readouterr().err


def _rules(card, basis="consolidated"):
    v = card["investors"][basis]
    return {**v["graham"], **v["buffett"]}


def test_missing_files_are_no_data_not_a_fail(demo_folder, tmp_path):
    d = tmp_path / "X"
    d.mkdir()
    for f in ("prices.csv", "results_consolidated.csv"):
        shutil.copy(demo_folder / "SAMPLECO" / f, d)
    (card,), _ = make_cards(Store(tmp_path), ["X"], tmp_path / "out")
    scored = {k for k, (ok, _) in _rules(card).items() if ok is not None}
    assert not any(w in k for k in scored for w in ("ratio", "debt", "ROE", "ROCE", "cash", "Dividends"))
    assert any("No actions.csv" in f for f in card["flags"])
    text = (tmp_path / "out" / "X.md").read_text(encoding="utf-8")
    assert "dividends are unknown" in text and "₹0.00" not in text and not re.search(r"\bnan\b|\bNone\b", text)


def test_only_required_columns(demo_folder, tmp_path):
    src, d = demo_folder / "SAMPLECO", tmp_path / "X"
    d.mkdir()
    shutil.copy(src / "prices.csv", d)
    for f, cols in (("results_consolidated.csv", ["quarter_end", "published", "revenue_cr", "net_profit_cr", "eps"]),
                    ("balance_consolidated.csv", ["date", "equity_owners_cr"]),
                    ("cashflow_consolidated.csv", ["period_end", "months", "operating_cash_flow_cr"])):
        pd.read_csv(src / f)[cols].to_csv(d / f, index=False)
    (card, _), _ = make_cards(Store(tmp_path), ["X", "X"], tmp_path / "out")
    rules = _rules(card)
    assert rules["ROE ≥ 15% (latest, owners' equity)"][0] is True
    assert all(rules[k][0] is None for k in ("Current ratio ≥ 2", "Low debt: debt/equity ≤ 0.5", "ROCE ≥ 15%", "Long-term debt ≤ net current assets"))
    assert card["bases"]["consolidated"]["balance"]["fcf_cr"] is None
    for f in ("X.md", "COMPARE.md", "SUMMARY.md"):
        assert not re.search(r"\bnan\b|\bNone\b", (tmp_path / "out" / f).read_text(encoding="utf-8"))


def test_a_real_loss_still_fails(demo_folder, tmp_path):
    shutil.copytree(demo_folder / "SAMPLECO", tmp_path / "X")
    p = tmp_path / "X" / "results_consolidated.csv"
    r = pd.read_csv(p)
    r.loc[r.index[-8:], ["net_profit_cr", "owners_net_profit_cr", "eps", "pbt_cr", "core_pbt_cr"]] *= -1
    r.to_csv(p, index=False)
    rules = _rules(build_card(Store(tmp_path), "X"))
    assert [ok for k, (ok, _) in rules.items() if k.startswith(("Earnings yield", "Profits backed", "ROE", "ROCE"))] == [False] * 5


@pytest.mark.parametrize("row,flagged", [("Stock split 1:10,", True), ("Stock split 1:10,0.1", False), ("Bonus 1:1,", False), ("Dividend - Rs 5,", False)])
def test_split_with_unreadable_ratio_is_flagged(demo_folder, tmp_path, row, flagged):
    shutil.copytree(demo_folder / "SAMPLECO", tmp_path / "X")
    (tmp_path / "X" / "actions.csv").write_text(f"ex_date,subject,factor\n2020-01-15,{row}\n")
    assert any("looks like a split" in f for f in build_card(Store(tmp_path), "X")["flags"]) is flagged
