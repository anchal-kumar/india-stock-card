"""Data layer: reads one folder per company and hands clean tables to the analysis.

    <data folder>/<SYMBOL>/
        company.json                          name, sector                              (optional)
        prices.csv                            raw daily closes                          (required)
        actions.csv                           splits, bonuses, dividends, demergers     (optional)
        results_<basis>.csv                   quarterly results, Rs crore
        balance_<basis>.csv                   balance sheets, Rs crore                  (optional)
        cashflow_<basis>.csv                  cumulative cash flows, Rs crore           (optional)
        shareholding.csv                      ownership pattern, %                      (optional)
        filings/<basis>/<quarter end>.json    written by `stock-card import-xbrl`       (optional)

<basis> is "standalone" or "consolidated". docs/DATA_FORMAT.md lists every column. Nothing here uses the
network.

Per-share values (EPS, dividends) are converted to today's share basis with the split / bonus factors that
took effect after the value was published, so that history is comparable with adjusted prices.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from . import xbrl

BASES = ("standalone", "consolidated")
# Events after which the price and per-share history describe a different company.
STRUCTURAL = ("demerger", "amalgamation", "scheme of arrangement", "spin", "hive")

RESULT_COLUMNS = ("quarter_end", "published", "months", "revenue_cr", "net_profit_cr", "owners_net_profit_cr", "eps",
                  "pbt_cr", "core_pbt_cr", "finance_cost_cr", "shares", "full_year_eps", "accounting_basis")


class DataError(ValueError):
    """A data file is missing or cannot be used; the message says which one and why."""


def quarter_index(d) -> int:
    d = pd.Timestamp(d)
    return d.year * 4 + (d.month - 1) // 3


# ── corporate-action text ────────────────────────────────────────────────────

_DIV = re.compile(r"(?:rs|re|inr|₹)\.?\s*(\d+(?:\.\d+)?)", re.I)
_DIV_PS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:/-)?\s*(?:rs\.?|re\.?)?\s*per\s*share", re.I)
_FACE_VALUE = re.compile(r"from\s*(?:rs\.?|re\.?|inr|₹)?\s*([\d.]+)\s*/?-?.*?to\s*(?:rs\.?|re\.?|inr|₹)?\s*([\d.]+)", re.I | re.S)
_BONUS = re.compile(r"bonus\s*(\d+)\s*:\s*(\d+)", re.I)


def dividend_amount(subject: str) -> float | None:
    """Rs per share across every dividend part of a subject, e.g.
    'Dividend - Rs 6.75 Per Share /Special Dividend - Rs 2.75 Per Share' -> 9.5. Not a dividend -> None."""
    text = re.sub(r"(\d)\.\.(\d)", r"\1.\2", subject or "")          # a typing error seen in real announcements
    vals = []
    for part in (p for p in re.split(r"/|\+|&", text) if "dividend" in p.lower()):
        m = _DIV.search(part) or _DIV_PS.search(part)
        if m:
            vals.append(float(m.group(1)))
    return round(sum(vals), 4) if vals else None


def price_factor(subject: str) -> float | None:
    """Price multiplier of a split, bonus or consolidation: 'Bonus 1:1' -> 0.5,
    'Face Value Split - From Rs 10/- To Re 1/-' -> 0.1. Anything else -> None."""
    s = (subject or "").lower()
    factor, found = 1.0, False
    if any(k in s for k in ("split", "sub-division", "subdivision", "consolidation")):
        m = _FACE_VALUE.search(s)
        if m:
            a, b = float(m.group(1)), float(m.group(2))
            if a > 0 and b > 0 and a != b:
                factor, found = factor * b / a, True
    for m in _BONUS.finditer(s):
        a, b = int(m.group(1)), int(m.group(2))
        if a > 0 and b > 0:
            factor, found = factor * b / (a + b), True
    return factor if found else None


# ── files ────────────────────────────────────────────────────────────────────

def _read(path: Path, required: tuple, dates: tuple) -> pd.DataFrame:
    try:
        df = pd.read_csv(path)
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as e:
        raise DataError(f"{path}: not a readable CSV file ({e})") from None
    df.columns = [str(c).strip().lower() for c in df.columns]
    missing = [c for c in required if c not in df]
    if missing:
        raise DataError(f"{path}: missing column(s) {', '.join(missing)}")
    for c in dates:
        try:
            df[c] = pd.to_datetime(df[c], format="%Y-%m-%d")
        except (ValueError, TypeError):
            raise DataError(f"{path}: column {c} must hold dates like 2026-03-31") from None
        if df[c].isna().any():
            raise DataError(f"{path}: column {c} has an empty date")
    return df


def _numbers(df: pd.DataFrame, cols, path: Path) -> pd.DataFrame:
    for c in cols:
        if c not in df:
            df[c] = np.nan
        try:
            df[c] = pd.to_numeric(df[c]).astype(float)
        except (ValueError, TypeError):
            raise DataError(f"{path}: column {c} must hold plain numbers (no commas or currency signs)") from None
    return df


class Store:
    """Read-only access to a data folder. Tables are cached for the life of the object."""

    def __init__(self, folder):
        self.folder = Path(folder)
        # cached per object, so two folders never mix
        for name in ("company", "prices", "actions", "quarters", "balance_sheets", "cash_flows"):
            setattr(self, name, lru_cache(maxsize=None)(getattr(self, name)))

    def symbols(self) -> list[str]:
        if not self.folder.is_dir():
            return []
        return sorted(p.name for p in self.folder.iterdir() if (p / "prices.csv").exists())

    def _path(self, symbol: str, name: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9&_.\-]+", symbol) or symbol.strip(".") == "":
            raise DataError(f"{symbol!r} is not a valid symbol")
        return self.folder / symbol / name

    def company(self, symbol: str) -> dict:
        p = self._path(symbol, "company.json")
        if not p.exists():
            return {}
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise DataError(f"{p}: not valid JSON ({e})") from None

    def sector(self, symbol: str) -> str | None:
        return self.company(symbol).get("sector")

    # ── prices and corporate actions ─────────────────────────────────────────

    def _raw_prices(self, symbol: str) -> pd.Series:
        p = self._path(symbol, "prices.csv")
        if not p.exists():
            raise DataError(f"{symbol}: no price file at {p}")
        d = _numbers(_read(p, ("date", "close"), ("date",)), ("close",), p)
        d = d[d.close > 0].drop_duplicates("date", keep="last").sort_values("date")
        if d.empty:
            raise DataError(f"{p}: no prices")
        return d.set_index("date").close

    def prices(self, symbol: str) -> pd.Series:
        """Daily closes adjusted for splits and bonuses (today's share basis)."""
        raw = self._raw_prices(symbol)
        mult = np.ones(len(raw))
        for a in self._factors(symbol).itertuples():
            mult[raw.index < a.ex_date] *= a.factor
        return raw * mult

    def last_date(self, symbol: str) -> pd.Timestamp:
        return self._raw_prices(symbol).index[-1]

    def actions(self, symbol: str) -> pd.DataFrame:
        """Corporate actions that have already happened. One announced with an ex-date after the last price is
        left out: it would rescale EPS but not yet the price, and so give a wrong P/E."""
        p = self._path(symbol, "actions.csv")
        if not p.exists():
            return pd.DataFrame({"ex_date": pd.Series(dtype="datetime64[ns]"), "subject": pd.Series(dtype=str),
                                 "factor": pd.Series(dtype=float), "dividend_ps": pd.Series(dtype=float)})
        a = _numbers(_read(p, ("ex_date", "subject"), ("ex_date",)), ("factor", "dividend_ps"), p)
        a["subject"] = a.subject.fillna("").astype(str).str.strip()
        # an amount given in the file wins over the one read from the text
        a["factor"] = a.factor.fillna(a.subject.map(price_factor).astype(float))
        a["dividend_ps"] = a.dividend_ps.fillna(a.subject.map(dividend_amount).astype(float))
        a = a[a.ex_date <= self.last_date(symbol)].drop_duplicates(["ex_date", "subject"])
        return a.sort_values("ex_date").reset_index(drop=True)

    def _factors(self, symbol: str) -> pd.DataFrame:
        a = self.actions(symbol)
        return a[a.factor.notna() & (a.factor > 0)]

    def split_factor_after(self, symbol: str, date) -> float:
        """Multiply a per-share value published on `date` by this to express it on today's share basis
        (0.5 after a 1:1 bonus)."""
        s = self._factors(symbol)
        s = s[s.ex_date > pd.Timestamp(date)]
        return float(s.factor.prod()) if len(s) else 1.0

    def dividends(self, symbol: str) -> pd.DataFrame:
        """Dividends per share by ex-date, as paid and on today's share basis."""
        a = self.actions(symbol)
        d = a[a.dividend_ps.notna() & (a.dividend_ps > 0)][["ex_date", "subject", "dividend_ps"]].copy()
        d = d.drop_duplicates(["ex_date", "dividend_ps"])
        d["dps_adj"] = [v * self.split_factor_after(symbol, t - pd.Timedelta(days=1))
                        for v, t in zip(d.dividend_ps, d.ex_date)]
        d["dps_adj"] = d.dps_adj.astype(float)
        return d.reset_index(drop=True)

    def dividends_without_amount(self, symbol: str) -> pd.DataFrame:
        a = self.actions(symbol)
        return a[a.subject.str.contains("dividend", case=False) & a.dividend_ps.isna()]

    def has_actions(self, symbol: str) -> bool:
        return self._path(symbol, "actions.csv").exists()

    def splits_without_factor(self, symbol: str) -> pd.DataFrame:
        a = self.actions(symbol)
        return a[a.subject.str.contains("split|sub-?division|bonus|consolidation", case=False) & a.factor.isna()]

    def corporate_events(self, symbol: str) -> pd.DataFrame:
        a = self.actions(symbol)
        x = a[a.dividend_ps.isna() & ~a.subject.str.contains("general meeting|agm|egm", case=False)]
        return x[["ex_date", "subject"]].reset_index(drop=True)

    def last_structural_event(self, symbol: str):
        ev = self.corporate_events(symbol)
        ev = ev[ev.subject.str.lower().str.contains("|".join(STRUCTURAL))]
        return (ev.ex_date.iloc[-1], ev.subject.iloc[-1]) if len(ev) else (None, None)

    # ── results ──────────────────────────────────────────────────────────────

    def _filings(self, symbol: str, basis: str) -> dict:
        """{quarter end: filing}, from results_<basis>.csv and imported XBRL files (an imported file wins)."""
        out = {}
        p = self._path(symbol, f"results_{basis}.csv")
        if p.exists():
            d = _numbers(_read(p, ("quarter_end", "published"), ("quarter_end", "published")),
                         [c for c in RESULT_COLUMNS if c not in ("quarter_end", "published", "accounting_basis")], p)
            tags = d.accounting_basis if "accounting_basis" in d else pd.Series([None] * len(d))
            if d.quarter_end.duplicated().any():
                raise DataError(f"{p}: the same quarter_end appears twice")
            for r, tag in zip(d.itertuples(), tags):
                if not (r.quarter_end.is_quarter_end and r.quarter_end == r.quarter_end.normalize()):
                    raise DataError(f"{p}: {r.quarter_end.date()} is not the last day of a quarter")
                num = lambda v, k=1.0: None if pd.isna(v) else float(v) * k
                out[f"{r.quarter_end:%Y-%m-%d}"] = {
                    "published": f"{r.published:%Y-%m-%d}",
                    "period_days": None if pd.isna(r.months) else round(r.months * 91.3 / 3),
                    "figures": {"revenue_lakh": num(r.revenue_cr, 100), "net_profit_lakh": num(r.net_profit_cr, 100),
                                "eps_basic": num(r.eps), "core_pbt_lakh": num(r.core_pbt_cr, 100),
                                "pbt_lakh": num(r.pbt_cr, 100), "finance_cost_lakh": num(r.finance_cost_cr, 100)},
                    "owners_np_lakh": num(r.owners_net_profit_cr, 100), "shares": num(r.shares),
                    "full_year_eps": num(r.full_year_eps), "accounting": "std" if pd.isna(tag) else str(tag)}
        for f in sorted(self._path(symbol, "filings").joinpath(basis).glob("*.json")):
            out[f.stem] = json.loads(f.read_text(encoding="utf-8"))
        return out

    def quarters(self, symbol: str, basis: str) -> pd.DataFrame:
        """One row per quarter as originally published. Money in Rs lakh (1 crore = 100 lakh), EPS in Rs."""
        fund = self._filings(symbol, basis)
        rows = []
        for qe in sorted(fund):
            f = fund[qe]
            fig, note = xbrl.quarter_figures(fund, qe)
            days = f.get("period_days")
            quarterly = not days or 80 <= days <= 100
            rows.append({"quarter_end": pd.Timestamp(qe), "published": pd.Timestamp(f["published"]), **fig,
                         "period_note": note, "shares": f.get("shares"), "fy_eps_filed": f.get("full_year_eps"),
                         "owners_np_lakh": f.get("owners_np_lakh") if quarterly else None, "accounting": f.get("accounting")})
        x = pd.DataFrame(rows)
        if x.empty:
            return x
        for c in ("revenue_lakh", "net_profit_lakh", "eps_basic", "core_pbt_lakh", "pbt_lakh", "finance_cost_lakh",
                  "shares", "fy_eps_filed", "owners_np_lakh"):
            x[c] = x[c].astype(float)
        if basis == "standalone":
            x["owners_np_lakh"] = x.net_profit_lakh
        x["q"] = [quarter_index(d) for d in x.quarter_end]
        # share count: as given, else profit / EPS
        alt = x.net_profit_lakh * 1e5 / x.eps_basic
        x["shares"] = x.shares.where(x.shares.notna(), alt.where((x.eps_basic.abs() > 0.05) & alt.gt(0)))
        # A company that changed accounting format (insurers did) reports revenue and profit that cannot be added
        # to, or compared with, those of the older format: keep only the format in use today.
        older = x.accounting != x.accounting.iloc[-1]
        x.loc[older, ["revenue_lakh", "net_profit_lakh", "core_pbt_lakh"]] = np.nan
        x["other_accounting"] = older
        return x

    # ── balance sheet, cash flow, ownership ──────────────────────────────────

    def balance_sheets(self, symbol: str, basis: str) -> pd.DataFrame:
        """One row per balance-sheet date, Rs crore. format: company, bank or lender."""
        cols = ("equity_owners_cr", "equity_total_cr", "debt_cr", "cash_cr", "lt_debt_cr", "current_assets_cr",
                "current_liabilities_cr", "total_assets_cr")
        best = {}
        for qe, f in self._filings(symbol, basis).items():
            for b in f.get("balance_sheets", []):
                if b["date"] not in best or b["date"] == qe:          # prefer the filing made for that date
                    best[b["date"]] = b
        x = pd.DataFrame(list(best.values()))
        if len(x):
            x["date"] = pd.to_datetime(x.date)
        p = self._path(symbol, f"balance_{basis}.csv")
        if p.exists():
            d = _numbers(_read(p, ("date", "equity_owners_cr"), ("date",)), cols, p)
            d["format"] = d["format"].fillna("company") if "format" in d else "company"
            if not d["format"].isin(("company", "bank", "lender")).all():
                raise DataError(f"{p}: format must be company, bank or lender")
            d["equity_total_cr"] = d.equity_total_cr.fillna(d.equity_owners_cr)
            x = d if x.empty else pd.concat([d[~d.date.isin(x.date)], x], ignore_index=True)
        if x.empty:
            return x
        for c in cols:
            x[c] = x[c].astype(float)
        return x[["date", "format", *cols]].sort_values("date").reset_index(drop=True)

    def cash_flows(self, symbol: str, basis: str) -> pd.DataFrame:
        """Cash flows since the start of the financial year (6 or 12 months), Rs crore."""
        rows = {qe: f["cash_flow"] for qe, f in self._filings(symbol, basis).items() if f.get("cash_flow")}
        x = pd.DataFrame([{"period_end": pd.Timestamp(qe), **c} for qe, c in rows.items()])
        p = self._path(symbol, f"cashflow_{basis}.csv")
        if p.exists():
            d = _numbers(_read(p, ("period_end", "months", "operating_cash_flow_cr"), ("period_end",)),
                         ("months", "operating_cash_flow_cr", "capex_cr"), p)
            d = d.rename(columns={"operating_cash_flow_cr": "ocf_cr"})[["period_end", "months", "ocf_cr", "capex_cr"]]
            x = d if x.empty else pd.concat([d[~d.period_end.isin(x.period_end)], x], ignore_index=True)
        if x.empty:
            return pd.DataFrame(columns=["period_end", "months", "ocf_cr", "capex_cr"])
        x["capex_cr"] = x.capex_cr.astype(float).abs()
        return x.sort_values("period_end").reset_index(drop=True)

    def shareholding(self, symbol: str) -> pd.DataFrame:
        p = self._path(symbol, "shareholding.csv")
        if not p.exists():
            return pd.DataFrame()
        d = _numbers(_read(p, ("date",), ("date",)),
                     ("promoter", "fii", "dii", "mutual_funds", "other_public", "pledged_pct_of_promoter_shares"), p)
        return d.sort_values("date").reset_index(drop=True)
