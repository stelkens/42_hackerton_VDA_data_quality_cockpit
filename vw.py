"""Shared VW-design helpers: Material Symbols icons, LED chips and website-style tables.

The Material Symbols font and the .ms-ic / .chip / .vw-table CSS live in app.py's
VW_CSS block; these helpers only emit the matching HTML.
"""
import html as _html

import pandas as pd


def ic(name, size=20):
    """Inline Material Symbols Outlined icon (the icon name is the font ligature)."""
    return f'<span class="ms-ic" style="font-size:{size}px" aria-hidden="true">{name}</span>'


def h1(icon, text):
    """Page title: icon + big VW-blue heading (render with unsafe_allow_html=True)."""
    return f'<div class="vw-h1">{ic(icon, 34)} <span>{_html.escape(str(text))}</span></div>'


def h2(icon, text):
    """Section heading: icon + VW-blue text (render with unsafe_allow_html=True)."""
    return f'<div class="vw-h2">{ic(icon)} <span>{_html.escape(str(text))}</span></div>'


def h2l(icon, text):
    """Large section heading: between h2 and h1 (render with unsafe_allow_html=True)."""
    return f'<div class="vw-h2l">{ic(icon, 28)} <span>{_html.escape(str(text))}</span></div>'


def led(kind, text):
    """Status chip with a coloured LED dot; kind: error, warning, ok, info."""
    return f'<span class="chip chip-{kind}"><i></i>{_html.escape(str(text))}</span>'


def table(df, max_rows=100, led_cols=(), link_col=None):
    """Static display table in website style. Columns named in led_cols render
    their value as a coloured LED chip (e.g. a severity column). The column named
    in link_col renders as an internal link; its href comes from a helper column
    named 'link', which is not shown as a column of its own."""
    if df is None or df.empty:
        return '<div class="vw-empty">No data</div>'
    df = df.head(max_rows)
    cols = [c for c in df.columns if not (link_col and c == "link")]
    headers = "".join(f"<th>{_html.escape(str(c))}</th>" for c in cols)
    rows = []
    for _, r in df.iterrows():
        cells = []
        for c in cols:
            v = r[c]
            try:
                v = "" if pd.isna(v) else str(v)
            except (TypeError, ValueError):
                v = str(v)
            if c in led_cols and v:
                cells.append(f"<td>{led(v, v)}</td>")
            elif c == link_col:
                cells.append(f'<td><a class="vw-link" href="{_html.escape(str(r["link"]))}">'
                             f"{_html.escape(v)}</a></td>")
            else:
                cls = ' class="num"' if pd.api.types.is_numeric_dtype(df[c]) else ""
                cells.append(f"<td{cls}>{_html.escape(v)}</td>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return ('<div class="vw-table-wrap"><table class="vw-table"><thead><tr>' + headers
            + "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>")
