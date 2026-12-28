"""Μικρά γραφήματα SVG χωρίς JS και χωρίς inline style (χρώματα από το style.css)."""
from markupsafe import Markup, escape

from .fmt import eur, gr_date, number

MONTHS = ["Ι", "Φ", "Μ", "Α", "Μ", "Ι", "Ι", "Α", "Σ", "Ο", "Ν", "Δ"]


def bars(cents: list[int]) -> Markup:
    top, out = max(cents) or 1, []
    for i, value in enumerate(cents):
        height, x = 110 * value / top, 8 + i * 28
        if value:
            out.append(f'<rect class="c-bar" x="{x}" y="{130 - height:.1f}" width="20" height="{height:.1f}" rx="4">'
                       f'<title>{eur(value)}</title></rect>')
            out.append(f'<text class="c-val" x="{x + 10}" y="{125 - height:.1f}">{number(value / 100)}</text>')
        out.append(f'<text class="c-lab" x="{x + 10}" y="147">{MONTHS[i]}</text>')
    return Markup(f'<svg class="chart" viewBox="0 0 344 152" role="img" aria-label="Έξοδα ανά μήνα σε ευρώ">'
                  f'<line class="c-axis" x1="4" x2="340" y1="130.5" y2="130.5"/>{"".join(out)}</svg>')


def line(points: list[tuple[str, float]], unit: str) -> Markup | None:
    if len(points) < 2:
        return None
    values = [v for _, v in points]
    low, high = min(values), max(values)
    span = high - low or 1
    xy = [(44 + 284 * i / (len(points) - 1), 104 - 84 * (v - low) / span) for i, (_, v) in enumerate(points)]
    dots = "".join(f'<circle class="c-dot" cx="{x:.1f}" cy="{y:.1f}" r="3.5"><title>{gr_date(d)}: {number(v, 1)}'
                   f'</title></circle>' for (x, y), (d, v) in zip(xy, points))
    path = " ".join(f"{x:.1f},{y:.1f}" for x, y in xy)
    return Markup(f'<svg class="chart" viewBox="0 0 344 134" role="img" aria-label="Κατανάλωση, {escape(unit)}">'
                  f'<text class="c-lab c-end" x="36" y="24">{number(high, 1)}</text>'
                  f'<text class="c-lab c-end" x="36" y="108">{number(low, 1)}</text>'
                  f'<polyline class="c-line" points="{path}"/>{dots}'
                  f'<text class="c-lab c-start" x="44" y="128">{gr_date(points[0][0])}</text>'
                  f'<text class="c-lab c-end" x="332" y="128">{gr_date(points[-1][0])}</text></svg>')
