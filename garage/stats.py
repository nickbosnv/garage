"""Κατανάλωση (από γέμισμα σε γέμισμα) και έξοδα."""
from collections import defaultdict
from datetime import date

from . import catalog


def _level(row) -> int | None:
    """Στάθμη μετά το γέμισμα: 100 για «γέμισα», ή το ποσοστό μπαταρίας."""
    if row["fuel"] == "electric" and row["pct_to"] is not None:
        return row["pct_to"]
    return 100 if row["full"] else None


def consumption(rows: list) -> dict:
    """rows: γεμίσματα ΜΙΑΣ οικογένειας, χρονολογικά. {per: {id: /100km}, avg, last}.
    Μετρά ανάμεσα σε δύο γεμίσματα ίδιας στάθμης (±2)· το «έχασα καταχώριση» κόβει την αλυσίδα."""
    per, segments, chain = {}, [], []
    for row in rows:
        if row["missed"]:
            segments.append(chain)
            chain = []
        chain.append(row)
        level = _level(row)
        if level is None or row["km"] is None:
            continue
        for back in range(len(chain) - 2, -1, -1):
            old = chain[back]
            if old["km"] is not None and _level(old) is not None and abs(_level(old) - level) <= 2:
                if row["km"] > old["km"]:
                    qty = sum(r["qty"] for r in chain[back + 1:])
                    per[row["id"]] = qty / 10 / (row["km"] - old["km"])
                break
    segments.append(chain)
    totals = [_longest(s) for s in segments]
    dist, qty = sum(t[0] for t in totals), sum(t[1] for t in totals)
    return {"per": per, "avg": qty / 10 / dist if dist else None, "last": list(per.values())[-1] if per else None}


def _longest(chain: list) -> tuple[int, int]:
    """(χλμ, ποσότητα) της μεγαλύτερης διαδρομής ανάμεσα σε γεμίσματα ίδιας στάθμης."""
    marks = [(i, _level(r), r["km"]) for i, r in enumerate(chain) if _level(r) is not None and r["km"] is not None]
    best = (0, 0)
    for n, (i, level, km) in enumerate(marks):
        for j, other, end in reversed(marks[n + 1:]):
            if abs(other - level) <= 2 and end - km > best[0]:
                best = (end - km, sum(r["qty"] for r in chain[i + 1:j + 1]))
                break
    return best


def by_fuel(conn, vehicle) -> dict[str, dict]:
    out = {}
    for fuel in filter(None, (vehicle["fuel1"], vehicle["fuel2"])):
        rows = conn.execute("SELECT * FROM entries WHERE vehicle_id=? AND grp='fuel' AND fuel=? "
                            "ORDER BY date, COALESCE(km, 0), id", (vehicle["id"], fuel)).fetchall()
        out[fuel] = consumption(rows) | {"name": catalog.FUELS[fuel][0], "unit": catalog.FUELS[fuel][1],
                                         "rows": rows, "count": len(rows)}
    return out


def rising(fuel: dict) -> bool:
    """Η τελευταία κατανάλωση είναι πάνω από 20% ψηλότερη από τον μέσο όρο των προηγούμενων (τουλάχιστον 3)."""
    values = list(fuel["per"].values())
    if len(values) < 4:
        return False
    before = values[:-1][-10:]
    return values[-1] > 1.2 * sum(before) / len(before)


def costs(conn, vehicle, year: int | None = None) -> dict:
    """Σύνολα ανά ομάδα, χιλιόμετρα της περιόδου και κόστος ανά χιλιόμετρο."""
    rows = conn.execute("SELECT * FROM entries WHERE vehicle_id=? ORDER BY date, id", (vehicle["id"],)).fetchall()
    picked = [r for r in rows if year is None or r["date"][:4] == str(year)]
    groups, months = defaultdict(int), defaultdict(int)
    for r in picked:
        if r["grp"] != "odo":
            groups[r["grp"]] += r["cost"]
            months[int(r["date"][5:7])] += r["cost"]
    before = [r["km"] for r in rows if r["km"] is not None and year is not None and r["date"] < f"{year}-01-01"]
    kms = [r["km"] for r in picked if r["km"] is not None]
    start = max(before) if before else (vehicle["start_km"] or (min(kms) if kms else 0))
    dist = max(0, max(kms) - start) if kms else 0
    total = sum(groups.values())
    return {"groups": dict(groups), "total": total, "km": dist, "per_km": total / dist if dist else None,
            "months": [months[m] for m in range(1, 13)]}


def years(conn, vehicle) -> list[int]:
    found = {int(r[0]) for r in conn.execute("SELECT DISTINCT substr(date,1,4) FROM entries WHERE vehicle_id=?",
                                             (vehicle["id"],))}
    return sorted(found | {date.today().year}, reverse=True)
