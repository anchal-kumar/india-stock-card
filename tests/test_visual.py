import copy
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd
import pytest

from india_stock_card.analysis import build_card
from india_stock_card.cli import main
from india_stock_card.demo import SHOWN
from india_stock_card.store import Store
from india_stock_card.visual import render_svg

EXAMPLES = Path(__file__).parents[1] / "examples"


@pytest.fixture(scope="module")
def sample(store):
    return build_card(store, "SAMPLECO")


def texts(svg):
    return [e.text for e in ET.fromstring(svg).iter("{http://www.w3.org/2000/svg}text")]


def test_picture_shows_the_numbers_on_the_card(sample):
    t, f = texts(render_svg(sample)), sample["bases"]["consolidated"]
    for value in (f"{f['pe']:.1f}×", f"{f['pe_normalised']:.1f}×", f"{f['pe_history']['median']:.1f}×", "1,121",
                  f"{f['rev_cagr_5y'] * 100:+.1f}%", f"{f['reverse_dcf']['12%'] * 100:+.1f}%"):
        assert value in t
    assert "Unusual quarter, likely a one-off" in t
    assert not any(x.startswith("Standalone: ") for x in t)          # only this view's warnings


@pytest.mark.parametrize("symbol", SHOWN)
def test_every_demo_company_can_be_drawn(store, symbol):
    svg = render_svg(build_card(store, symbol))
    assert not re.search(r"\b(nan|inf|none)\b", svg.split("</title>")[1].replace('"none"', ""), re.I)


def test_loss_missing_figures_and_special_characters(sample):
    c = copy.deepcopy(sample)
    c["name"] = 'A&B <"Tools"> Ltd'
    f = c["bases"]["consolidated"]
    f.update(pe=None, pe_normalised=None, pe_history={"now": None, "median": 30.0, "pct": None, "months": 106},
             ttm_revenue_growth=-0.2, reverse_dcf={"12%": None}, rev_cagr_5y=None)
    for r, v in zip(f["quarters_table"], [-300, 120, None, 0, -1121, 40, -5, 1]):
        r["np_cr"] = v
    t = texts(render_svg(c))
    assert 'A&B <"Tools"> Ltd' in t and "-1,121" in t and "-20.0%" in t
    assert any(x.startswith("No P/E now") for x in t)


def test_short_history_draws_no_range(store):
    assert any("no range is drawn" in x for x in texts(render_svg(build_card(store, "NEWCO"))))


def test_falls_back_to_the_other_basis(sample):
    c = copy.deepcopy(sample)
    c["bases"]["consolidated"] = None
    assert any("standalone results" in x for x in texts(render_svg(c)))
    c["bases"]["standalone"] = None
    assert render_svg(c) is None


def test_only_the_demo_is_marked_as_made_up(demo_folder, tmp_path):
    assert main(["demo", "--data", str(tmp_path / "d"), "--out", str(tmp_path / "demo")]) == 0
    assert main(["card", "SAMPLECO", "--data", str(demo_folder), "--out", str(tmp_path / "own"), "--quiet"]) == 0
    made_up = (tmp_path / "demo" / "SAMPLECO.svg").read_text(encoding="utf-8")
    assert "Made-up company data" in made_up
    assert "Made-up" not in (tmp_path / "own" / "SAMPLECO.svg").read_text(encoding="utf-8")
    # the picture in the README is this command's own output; regenerate it when this fails
    assert made_up == (EXAMPLES / "SAMPLECO.svg").read_text(encoding="utf-8")


def _drawn(folder, symbol="X"):
    svg = render_svg(build_card(Store(folder), symbol))
    assert "nan" not in re.sub("financial", "", svg, flags=re.I).lower()
    return texts(svg)


def test_blank_profit_cell_and_only_required_columns(demo_folder, tmp_path):
    shutil.copytree(demo_folder / "SAMPLECO", tmp_path / "X")
    p = tmp_path / "X" / "results_consolidated.csv"
    r = pd.read_csv(p)
    r.loc[len(r) - 2, "net_profit_cr"] = None
    r.to_csv(p, index=False)
    assert "—" in _drawn(tmp_path)
    r[["quarter_end", "published", "revenue_cr", "net_profit_cr", "eps"]].to_csv(p, index=False)
    _drawn(tmp_path)


def test_prices_alone_give_a_card_but_no_picture(demo_folder, tmp_path):
    (tmp_path / "X").mkdir()
    shutil.copy(demo_folder / "SAMPLECO" / "prices.csv", tmp_path / "X")
    assert main(["card", "X", "--data", str(tmp_path), "--out", str(tmp_path / "out"), "--quiet"]) == 0
    assert (tmp_path / "out" / "X.md").exists() and not (tmp_path / "out" / "X.svg").exists()


def test_warning_is_not_cut_at_an_abbreviation(sample):
    c = copy.deepcopy(sample)
    c["flags"] = ["'Face Value Split From Rs. 10' on 2026-01-05 looks like a split: prices, EPS and P/E are NOT adjusted for it."]
    assert "NOT adjusted for it." in " ".join(texts(render_svg(c)))
