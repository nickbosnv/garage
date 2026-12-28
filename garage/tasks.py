"""Υπενθυμίσεις: τι έρχεται, πόσο επείγει, και ΠΡΟΤΑΣΗ για την επόμενη φορά (ο χρήστης τη διορθώνει)."""
from datetime import date

from . import catalog, db
from .fmt import add_months

ORDER = {"late": 0, "soon": 1, "ok": 2, "unset": 3}


def current_km(conn, vehicle) -> int:
    top = conn.execute("SELECT MAX(km) FROM entries WHERE vehicle_id=?", (vehicle["id"],)).fetchone()[0]
    return max(top or 0, vehicle["start_km"])


def legal_dates(first_reg: str | None, today: date) -> dict[str, str]:
    """ΚΤΕΟ στα 4 χρόνια και μετά ανά 2· κάρτα καυσαερίων στις ενδιάμεσες επετείους· τέλη στις 31/12."""
    out = {"tax": date(today.year, 12, 31).isoformat()}
    if first_reg:
        start = date.fromisoformat(first_reg)
        for years in range(1, 100):
            due = add_months(start, years * 12)
            if due >= today:
                code = "kteo" if years >= 4 and years % 2 == 0 else "kek"
                out.setdefault(code, due.isoformat())
            if {"kteo", "kek"} <= out.keys():
                break
    return out


def seed(conn, vehicle, today: date | None = None) -> None:
    """Αρχικές υπενθυμίσεις νέου οχήματος, όλες ως «πρόταση» (confirmed=0)."""
    dates = legal_dates(vehicle["first_reg"], today or date.today())
    burns = {vehicle["fuel1"], vehicle["fuel2"]} & catalog.COMBUSTION
    for code in catalog.SEED:
        label, _, kinds, _ = catalog.ITEMS[code]
        if vehicle["kind"] not in kinds or (code in ("oil", "kek") and not burns):
            continue
        if code == "kteo" and vehicle["kind"] == "moto" and (vehicle["cc"] or 999) <= 50:
            continue
        every_km, months = catalog.interval(code, vehicle["kind"])
        db.insert(conn, "tasks", {"vehicle_id": vehicle["id"], "code": code, "label": label, "every_km": every_km,
                                  "every_months": months, "next_date": dates.get(code)})


def status(task, km: int, kind: str, today: date) -> dict:
    """{state, days, km_left}: ό,τι έρθει πρώτο, ημερομηνία ή χιλιόμετρα."""
    days = (date.fromisoformat(task["next_date"]) - today).days if task["next_date"] else None
    left = task["next_km"] - km if task["next_km"] is not None else None
    if days is None and left is None:
        state = "unset"
    elif (days is not None and days < 0) or (left is not None and left <= 0):
        state = "late"
    elif (days is not None and days <= max(catalog.DAYS_BEFORE)) or (
            left is not None and left <= catalog.KM_BEFORE[kind]):
        state = "soon"
    else:
        state = "ok"
    return {"state": state, "days": days, "km_left": left}


def listing(conn, vehicle, today: date | None = None) -> list[dict]:
    today, km = today or date.today(), current_km(conn, vehicle)
    rows = [dict(t) | status(t, km, vehicle["kind"], today)
            for t in conn.execute("SELECT * FROM tasks WHERE vehicle_id=?", (vehicle["id"],))]
    return sorted(rows, key=lambda t: (ORDER[t["state"]], t["days"] if t["days"] is not None else 9999, t["label"]))


def propose(conn, vehicle, code: str | None, label: str, done: str, km: int | None) -> dict:
    """Πρόταση επόμενης φοράς μετά από εργασία. Κρατά τα διαστήματα που έχει ήδη ορίσει ο χρήστης."""
    task = conn.execute("SELECT * FROM tasks WHERE vehicle_id=? AND label=?", (vehicle["id"], label)).fetchone()
    every_km, months = (task["every_km"], task["every_months"]) if task else catalog.interval(code, vehicle["kind"])
    base = date.fromisoformat(done)
    legal = code in catalog.ITEMS and catalog.ITEMS[code][1] == "legal"
    if task and legal and task["next_date"]:
        due = date.fromisoformat(task["next_date"])
        if abs((due - base).days) <= 60:  # πλήρωσε λίγο νωρίτερα/αργότερα: η λήξη δεν μετακινείται
            base = due
    next_date = add_months(base, months) if months else None
    if code == "kek" and next_date:  # τη χρονιά του ΚΤΕΟ δεν χρειάζεται ξεχωριστή κάρτα
        kteo = conn.execute("SELECT next_date FROM tasks WHERE vehicle_id=? AND code='kteo'", (vehicle["id"],)).fetchone()
        if kteo and kteo[0] and abs((date.fromisoformat(kteo[0]) - next_date).days) <= 60:
            next_date = add_months(next_date, 12)
    return {"id": task["id"] if task else None, "code": code, "label": label, "every_km": every_km,
            "every_months": months, "next_km": km + every_km if km is not None and every_km else None,
            "next_date": next_date.isoformat() if next_date else None}


def renew(conn, vehicle, eid: int, until: str | None = None) -> list[dict]:
    """Νέα εργασία ή χαρτί: η υπενθύμιση που υπήρχε καταργείται και παίρνει την επόμενη ημερομηνία/χλμ.
    `until` = λήξη γραμμένη στο έγγραφο. Παλιό χαρτί που μπαίνει εκ των υστέρων δεν γυρίζει τίποτα πίσω."""
    entry = conn.execute("SELECT * FROM entries WHERE id=?", (eid,)).fetchone()
    items = conn.execute("SELECT * FROM entry_items WHERE entry_id=? ORDER BY rowid", (eid,)).fetchall()
    km, done = entry["km"] if entry["km"] is not None else current_km(conn, vehicle), []
    for item in items:
        old = conn.execute("SELECT * FROM tasks WHERE vehicle_id=? AND label=?", (vehicle["id"], item["label"])).fetchone()
        newer = conn.execute("SELECT 1 FROM entries e JOIN entry_items i ON i.entry_id=e.id WHERE e.vehicle_id=? AND i.label=? "
                             "AND e.date>?", (vehicle["id"], item["label"], entry["date"])).fetchone()
        if old is None or newer:
            continue
        new = propose(conn, vehicle, item["code"], item["label"], entry["date"], km)
        if until and len(items) == 1 and entry["grp"] == "legal":
            new["next_date"] = until
        elif any(old[k] and new[k] and new[k] < old[k] for k in ("next_date", "next_km")):
            continue
        db.update(conn, "tasks", old["id"], {"next_km": new["next_km"], "next_date": new["next_date"], "confirmed": 0,
                                             "entry_id": eid, "prev_km": old["next_km"], "prev_date": old["next_date"]})
        done.append({"label": item["label"], "old": old["next_date"], "new": new["next_date"]})
    return done


def undo(conn, eid: int) -> None:
    """Η καταχώριση διαγράφεται: η υπενθύμιση που είχε ανανεώσει ξαναγίνεται όπως ήταν."""
    conn.execute("UPDATE tasks SET next_km=prev_km, next_date=prev_date, entry_id=NULL WHERE entry_id=?", (eid,))
