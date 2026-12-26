"""Draw a card (dict from analysis.build_card) as one SVG picture: P/E against history, quarterly profit, growth.

It shows only figures that are on the card, and like the card it gives no fair value, no total score and no verdict.
"""
from __future__ import annotations

from datetime import date
from html import escape
from textwrap import wrap

W, PAD = 880, 32
BG, PANEL, GRID = "#0d1117", "#161b22", "#30363d"
INK, SOFT = "#e6edf3", "#a3adb8"                        # text
MUTED, ACCENT, SECOND, WARN = "#6e7681", "#4f98f0", "#10b981", "#c9901f"   # marks
FONT = "-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"


def _cut(s, n):
    s = str(s)
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def _wrap(flag, n=118, most=2):
    """A warning as one or two lines; the full text is always on the card."""
    return wrap(flag[:1].upper() + flag[1:], n, max_lines=most, placeholder=" …")


def _num(v):
    """None for a blank cell (NaN), so that nothing is drawn for it."""
    return None if v is None or v != v else v


def _text(x, y, s, size=13, fill=INK, weight=400, anchor="start"):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" font-weight="{weight}" '
            f'text-anchor="{anchor}">{escape(str(s))}</text>')


def _rect(x, y, w, h, fill, r=0):
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(w, 0):.1f}" height="{max(h, 0):.1f}" rx="{r}" fill="{fill}"/>'


def _line(x1, y1, x2, y2, stroke, width=1.0, dash=""):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" stroke-width="{width}"{d}/>'


def _dot(x, y, fill, r=7):
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{fill}" stroke="{PANEL}" stroke-width="2"/>'


def _diamond(x, y, fill, r=7):
    return f'<path d="M{x:.1f} {y - r:.1f}l{r} {r}l-{r} {r}l-{r} -{r}z" fill="{fill}" stroke="{PANEL}" stroke-width="2"/>'


def _month(iso):
    return date.fromisoformat(iso).strftime("%b %y")


def _pe_panel(card, f, basis, y):
    h = f["pe_history"]
    median, sector = h.get("median"), (card.get("peers") or {}).get(f"pe_{basis}_median")
    norm = f.get("pe_normalised")
    shown = [("Reported now", f["pe"], "dot", MUTED if norm else ACCENT)]
    if norm:
        shown.append(("Without one-offs (approx.)", norm, "dot", ACCENT))
    shown += [(f"Own median, {h['months']} months", median, "tick", INK), ("Sector median", sector, "diamond", SECOND)]
    out = [_rect(PAD, y, W - 2 * PAD, 164, PANEL, 8), _text(PAD + 20, y + 28, "Price to earnings (P/E) against its own history", 15, INK, 600)]
    step = (W - 2 * PAD - 40) / len(shown)
    for i, (label, v, mark, color) in enumerate(shown):
        x = PAD + 20 + i * step
        out.append({"dot": _dot(x + 6, y + 53, color, 6), "tick": _rect(x + 5, y + 46, 3, 14, color),
                    "diamond": _diamond(x + 6, y + 53, color, 6)}[mark])
        out.append(_text(x + 19, y + 57, label, 12, SOFT))
        out.append(_text(x + 19, y + 84, "—" if v is None else f"{v:,.1f}×", 22, INK, 600))
    if h.get("min") is None:                              # no range, no strip: two dots alone would exaggerate a small gap
        why = ("No P/E now: the last 12 months made a loss, or results are missing." if f["pe"] is None
               else "Less than 12 months of comparable P/E history, so no range is drawn.")
        return out + [_text(PAD + 20, y + 122, why, 13, SOFT)], 164
    values = [v for _, v, _, _ in shown if v is not None] + [h["min"], h["max"]]
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1.0
    x0, x1 = PAD + 34, W - PAD - 34
    at = lambda v: x0 + (v - lo) / span * (x1 - x0)
    mid = y + 118
    out += [_line(x0, mid, x1, mid, GRID), _rect(at(h["min"]), mid - 5, at(h["max"]) - at(h["min"]), 10, GRID, 5)]
    note = f"Grey band: lowest to highest month-end P/E in its own history ({h['min']:,.1f}× to {h['max']:,.1f}×)"
    for _, v, mark, color in reversed(shown):
        if v is not None:
            out.append({"dot": _dot(at(v), mid, color), "tick": _rect(at(v) - 1.5, mid - 12, 3, 24, color),
                        "diamond": _diamond(at(v), mid, color)}[mark])
    out.append(_text(PAD + 20, y + 150, note, 12, SOFT))
    return out, 164


def _profit_panel(f, x, y, w, h):
    odd = {u[:10] for u in f.get("unusual_quarters") or []}
    rows = f["quarters_table"][-8:]
    out = [_rect(x, y, w, h, PANEL, 8), _text(x + 20, y + 28, "Net profit by quarter, ₹ crore", 15, INK, 600)]
    if any(r["quarter_end"] in odd for r in rows):
        out += [_rect(x + 20, y + 42, 10, 10, WARN, 2), _text(x + 36, y + 51, "Unusual quarter, likely a one-off", 12, SOFT)]
    vals = [v for r in rows if (v := _num(r["np_cr"])) is not None]
    if not vals:
        return out + [_text(x + 20, y + 100, "No quarterly profit in the data.", 13, SOFT)]
    top, bottom = y + 84, y + h - (52 if min(vals) < 0 else 38)
    hi, lo = max(vals + [0]), min(vals + [0])
    scale = (bottom - top) / ((hi - lo) or 1.0)
    zero = top + hi * scale
    band = (w - 40) / len(rows)
    bar = min(24.0, band * 0.6)
    for i, r in enumerate(rows):
        c, v = x + 20 + band * (i + 0.5), _num(r["np_cr"])
        out.append(_text(c, y + h - 14, _month(r["quarter_end"]), 11, SOFT, anchor="middle"))
        if v is None:
            out.append(_text(c, zero - 6, "—", 12, SOFT, anchor="middle"))
            continue
        size = abs(v) * scale
        rad, a, b = min(4.0, size), c - bar / 2, c + bar / 2
        s = -1 if v >= 0 else 1                         # rounded at the data end, square at zero
        end = zero + s * size
        out.append(f'<path d="M{a:.1f} {zero:.1f}V{end - s * rad:.1f}Q{a:.1f} {end:.1f} {a + rad:.1f} {end:.1f}'
                   f'H{b - rad:.1f}Q{b:.1f} {end:.1f} {b:.1f} {end - s * rad:.1f}V{zero:.1f}z" '
                   f'fill="{WARN if r["quarter_end"] in odd else ACCENT}"/>')
        out.append(_text(c, end - 6 if v >= 0 else end + 14, f"{v:,.0f}", 11, INK, anchor="middle"))
    return out + [_line(x + 20, zero, x + w - 20, zero, MUTED)]


def _growth_panel(f, x, y, w, h):
    # Growth in reported EPS is left out on purpose: a one-off quarter inside it would look like delivered growth.
    rows = [("Revenue, last 5 financial years", f.get("rev_cagr_5y"), SECOND), ("Revenue, last 12 months", f.get("ttm_revenue_growth"), SECOND),
            ("Pre-tax profit before exceptional items, last 12 months", f.get("ttm_core_pbt_growth"), SECOND),
            ("EPS, assumed by the price for the next 10 years", (f.get("reverse_dcf") or {}).get("12%"),
             MUTED if f.get("pe_normalised") else ACCENT)]               # grey, like the reported P/E: one-offs are inside it
    rows = [(label, _num(v), color) for label, v, color in rows]
    out = [_rect(x, y, w, h, PANEL, 8), _text(x + 20, y + 28, "Growth a year: delivered and assumed", 15, INK, 600)]
    vals = [v for _, v, _ in rows if v is not None] + [0.0]
    lo, hi = min(vals), max(vals)
    left, right = x + 20, x + w - 78
    scale = (right - left) / ((hi - lo) or 1.0)
    zero = left - lo * scale
    for i, (label, v, color) in enumerate(rows):
        t = y + 58 + i * 42
        out.append(_text(left, t, label, 12, SOFT))
        if lo < 0:
            out.append(_line(zero, t + 6, zero, t + 20, MUTED))
        if v is not None:
            out.append(_rect(min(zero, zero + v * scale), t + 8, abs(v) * scale, 10, color, 3))
        out.append(_text(x + w - 20, t + 18, "—" if v is None else f"{v * 100:+.1f}%", 14, INK, 600, "end"))
    note = "At a 12% required return, on reported EPS"
    if f.get("pe_normalised"):
        note += ", one-offs included"
    return out + [_text(left, y + h - 14, note, 11, SOFT)]


def render_svg(card: dict, basis: str = "consolidated", note: str | None = None) -> str | None:
    """The card as an SVG picture, or None if it has no results. Falls back to the other basis if this one is missing."""
    if not card["bases"].get(basis):
        basis = next((b for b, v in card["bases"].items() if v), None)
        if basis is None:
            return None
    f, pr = card["bases"][basis], card["price"]
    other = {"standalone": "consolidated", "consolidated": "standalone"}[basis]
    flags = [x.removeprefix(f"{basis}: ") for x in card["flags"] if not x.startswith(f"{other}: ")]
    name = card.get("name") or card["symbol"]

    out = [_text(PAD, 48, _cut(name, 42), 26, INK, 700),
           _text(PAD, 72, _cut(" · ".join(x for x in (card["symbol"], card.get("sector"), f"{basis} results") if x), 85), 13, SOFT),
           _text(W - PAD, 48, f"₹{pr['price']:,.2f}", 26, INK, 700, "end"),
           _text(W - PAD, 72, f"close of {pr['price_date']}", 13, SOFT, anchor="end")]
    y = 92
    if flags:
        lines = [line for x in flags[:3] for line in _wrap(x)]
        if len(flags) > 3:
            lines.append(f"and {len(flags) - 3} more on the card")
        height = 38 + 19 * len(lines)
        out += [_rect(PAD, y, W - 2 * PAD, height, PANEL, 8), _rect(PAD, y, 4, height, WARN),
                f'<path d="M{PAD + 28} {y + 12}l9 16h-18z" fill="{WARN}"/>', _text(PAD + 28, y + 26, "!", 11, BG, 700, "middle"),
                _text(PAD + 46, y + 25, "Read first", 14, INK, 600)]
        out += [_text(PAD + 20, y + 46 + 19 * i, s, 13, SOFT) for i, s in enumerate(lines)]
        y += height + 16
    part, height = _pe_panel(card, f, basis, y)
    out += part
    y += height + 16
    half, h = (W - 2 * PAD - 16) / 2, 246
    out += _profit_panel(f, PAD, y, half, h) + _growth_panel(f, PAD + half + 16, y, half, h)
    y += h + 26
    out.append(_text(PAD, y, "Facts and comparisons only, not investment advice", 12, SOFT))
    if note:
        out.append(_text(W - PAD, y, note, 12, INK, 600, "end"))
    H = y + 20
    pe = "no P/E" if f["pe"] is None else f"P/E {f['pe']:.1f}"
    title = escape(f"{name}: {pe}, {basis} results, {card['asof']}" + (f". {note}" if note else ""))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
            f'font-family="{FONT}">\n<title>{title}</title>\n{_rect(0, 0, W, H, BG, 12)}\n' + "\n".join(out) + "\n</svg>\n")
