"""Command line: stock-card demo | card SYMBOL ... | import-xbrl SYMBOL FILE ..."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import pandas as pd

from . import __version__, demo, report, visual, xbrl
from .analysis import BOND_YIELD, build_card
from .extra import extras
from .store import BASES, DataError, Store


def _write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip("\n") + "\n", encoding="utf-8")


def make_cards(store: Store, symbols, out: Path, basis="consolidated", bond_yield=BOND_YIELD, peers=True, note=None):
    """Build and save the cards. Returns (cards, {symbol: error}); one bad company does not stop the rest."""
    cards, failed = [], {}
    for s in symbols:
        try:
            card = build_card(store, s, peers=peers, bond_yield=bond_yield)
            card["extra"] = extras(store, card)
        except DataError as e:
            failed[s] = str(e)
            continue
        cards.append(card)
        _write(out / f"{s}.md", report.render(card) + "\n" + report.render_extra(card))
        picture = visual.render_svg(card, basis, note)
        if picture:
            _write(out / f"{s}.svg", picture)
        _write(out / f"{s}.json", json.dumps(card, indent=1, default=str, ensure_ascii=False))
    if len(cards) > 1:
        _write(out / "COMPARE.md", report.render_compare(cards, basis))
        _write(out / "COMPARE.csv", report.compare_csv(cards, basis))
        _write(out / "SUMMARY.md", report.render_summary(cards))
    return cards, failed


def cmd_card(a) -> int:
    store = Store(a.data)
    cards, failed = make_cards(store, a.symbols, a.out, a.basis, a.bond_yield / 100, not a.no_peers)
    for c in cards:
        if not a.quiet:
            print((a.out / f"{c['symbol']}.md").read_text(encoding="utf-8"))
    if len(cards) > 1:
        print((a.out / "SUMMARY.md").read_text(encoding="utf-8"))
    if cards:
        print(f"Saved in {a.out}")
    for s, e in failed.items():
        print(f"{s}: {e}", file=sys.stderr)
    return 1 if failed else 0


def cmd_demo(a) -> int:
    folder = Path(a.data)
    if folder.exists() and any(folder.iterdir()):
        print(f"{folder} is not empty; choose another folder with --data", file=sys.stderr)
        return 1
    demo.write(folder)
    cards, _ = make_cards(Store(folder), demo.SHOWN, a.out, note="Made-up company data")
    print((a.out / f"{demo.SHOWN[0]}.md").read_text(encoding="utf-8"))
    print(f"Every company and number above is made up.\nInput files: {folder}\nCards: {a.out}")
    return 0


def cmd_import(a) -> int:
    if not re.fullmatch(r"[A-Za-z0-9&_.\-]+", a.symbol) or not a.symbol.strip("."):
        print(f"{a.symbol!r} is not a valid symbol", file=sys.stderr)
        return 1
    try:
        published = pd.to_datetime(a.published, format="%Y-%m-%d")
        f = xbrl.parse(Path(a.file).read_text(encoding="utf-8", errors="replace"), a.quarter)
    except (OSError, ValueError) as e:
        print(f"{a.file}: {e}", file=sys.stderr)
        return 1
    if published < pd.Timestamp(f["quarter_end"]):
        print(f"--published {a.published} is before the quarter ended ({f['quarter_end']})", file=sys.stderr)
        return 1
    f["published"] = a.published
    out = Path(a.data) / a.symbol / "filings" / a.basis / f"{f['quarter_end']}.json"
    if out.exists() and not a.replace:
        print(f"{out} exists already; add --replace to overwrite it (cards are meant to use the ORIGINAL filing)", file=sys.stderr)
        return 1
    _write(out, json.dumps(f, indent=1))
    g = f["figures"]
    show = lambda k: "none" if g[k] is None else f"Rs {g[k] / 100:,.0f} crore"
    print(f"{a.symbol} {a.basis}, period ending {f['quarter_end']} ({f['period_days'] + 1} days): revenue {show('revenue_lakh')}, "
          f"net profit {show('net_profit_lakh')}, EPS {g['eps_basic']} -> {out}")
    return 0


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):                  # ₹ and ✅ on a Windows console
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="stock-card", description="Research card for Indian listed companies, from your own data files.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    data = os.environ.get("STOCK_CARD_DATA", "data")

    p = sub.add_parser("demo", help="write made-up companies and build their cards")
    p.add_argument("--data", type=Path, default=Path("demo-data"))
    p.add_argument("--out", type=Path, default=Path("demo-cards"))
    p.set_defaults(fn=cmd_demo)

    p = sub.add_parser("card", help="build cards; two or more symbols also give a comparison")
    p.add_argument("symbols", nargs="+", metavar="SYMBOL")
    p.add_argument("--data", type=Path, default=Path(data), help="data folder (default: $STOCK_CARD_DATA or ./data)")
    p.add_argument("--out", type=Path, default=Path("cards"))
    p.add_argument("--basis", choices=BASES, default="consolidated", help="figures used in the comparison and the picture")
    p.add_argument("--bond-yield", type=float, default=BOND_YIELD * 100, metavar="PCT", help="10-year government bond yield (default %(default)s)")
    p.add_argument("--no-peers", action="store_true", help="skip the sector medians")
    p.add_argument("--quiet", action="store_true", help="do not print the cards")
    p.set_defaults(fn=cmd_card)

    p = sub.add_parser("import-xbrl", help="add a results XBRL file you downloaded")
    p.add_argument("symbol", metavar="SYMBOL")
    p.add_argument("file")
    p.add_argument("--published", required=True, metavar="YYYY-MM-DD", help="the day the results were published")
    p.add_argument("--basis", choices=BASES, required=True)
    p.add_argument("--quarter", metavar="YYYY-MM-DD", help="quarter end, if not the latest in the file")
    p.add_argument("--data", type=Path, default=Path(data))
    p.add_argument("--replace", action="store_true")
    p.set_defaults(fn=cmd_import)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
