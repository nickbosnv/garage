"""Καταχώριση, διόρθωση και διαγραφή: καύσιμα, εργασίες, χιλιόμετρα. Και οι υπενθυμίσεις."""
from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from . import catalog, db, photos, scan, tasks
from .fmt import BadInput, day, gr_date, km as show_km, plain, scaled, whole
from .web import conn, vehicle_or_404

bp = Blueprint("forms", __name__)
GROUPS = ("service", "legal", "other")


def _text(name: str, limit: int = 120) -> str | None:
    return request.form.get(name, "").strip()[:limit] or None


def km_warning(vid: int, when: str, value: int | None, skip: int = 0) -> str | None:
    """Τα χιλιόμετρα πρέπει να μεγαλώνουν με τον χρόνο."""
    if value is None:
        return None
    ask = "SELECT {}(km) FROM entries WHERE vehicle_id=? AND id<>? AND km IS NOT NULL AND date{}?"
    low = conn().execute(ask.format("MAX", "<"), (vid, skip, when)).fetchone()[0]
    high = conn().execute(ask.format("MIN", ">"), (vid, skip, when)).fetchone()[0]
    if low is not None and value < low:
        return f"Σε προηγούμενη ημερομηνία υπάρχουν ήδη {show_km(low)} χλμ, και τώρα έγραψες {show_km(value)}."
    if high is not None and value > high:
        return f"Σε επόμενη ημερομηνία υπάρχουν {show_km(high)} χλμ, και τώρα έγραψες {show_km(value)}."
    if low is not None and value - low > 20000:
        return f"Είναι {show_km(value - low)} χλμ παραπάνω από την προηγούμενη καταχώριση."
    return None


def read_common() -> dict:
    return {"date": day(request.form.get("date"), future=False) or date.today().isoformat(),
            "km": whole(request.form.get("km"), "Χιλιόμετρα"), "place": _text("place"), "note": _text("note", 1000)}


def read_fuel(vehicle, fuel: str) -> tuple[dict, str | None]:
    """Από ποσότητα, τιμή μονάδας και σύνολο αρκούν τα δύο. Επιστρέφει (τιμές, προειδοποίηση)."""
    qty = scaled(request.form.get("qty"), 1000, "Ποσότητα")
    price = scaled(request.form.get("price"), 1000, "Τιμή μονάδας")
    cost = scaled(request.form.get("cost"), 100, "Σύνολο")
    if not qty and price and cost:
        qty = round(cost * 10_000 / price)
    if not qty:
        raise BadInput("Συμπλήρωσε ποσότητα, ή τιμή μονάδας και σύνολο.")
    if cost is None and price is not None:
        cost = round(qty * price / 10_000)
    if cost is None:
        raise BadInput("Συμπλήρωσε σύνολο ή τιμή μονάδας.")
    if price is None:
        price = round(cost * 10_000 / qty)
    expected, warn = qty * price / 10_000, None
    if abs(expected - cost) > max(5, 0.02 * expected):
        warn = "Η ποσότητα επί την τιμή δεν βγάζει το σύνολο. Αν είχες έκπτωση, είναι εντάξει."
    products = catalog.FUELS[fuel][2]
    product = request.form.get("product")
    values = {"grp": "fuel", "fuel": fuel, "product": product if product in products else products[0], "qty": qty,
              "price": price, "cost": cost, "full": int("full" in request.form), "missed": int("missed" in request.form)}
    if fuel == "electric":
        for key in ("pct_from", "pct_to"):
            values[key] = whole(request.form.get(key), "Ποσοστό μπαταρίας", 100)
    return values, warn


def read_items(vehicle, group: str) -> list[tuple[str | None, str]]:
    allowed = dict(catalog.items_for(vehicle["kind"], group))
    chosen = [(c, allowed[c]) for c in dict.fromkeys(request.form.getlist("item")) if c in allowed]
    extra = request.form.get("extra", "").replace("\n", ",").split(",")
    chosen += [(None, label.strip()[:80]) for label in extra if label.strip()]
    if not chosen:
        raise BadInput("Διάλεξε τι έγινε, ή γράψ' το στο «Κάτι άλλο».")
    return chosen


def _save(vehicle, group: str, entry, fuel: str | None):
    """Ελέγχει και αποθηκεύει. Επιστρέφει (id, εργασίες) ή σηκώνει BadInput / Unsure."""
    values, items, warn = read_common(), [], None
    if group == "fuel":
        more, warn = read_fuel(vehicle, fuel)
        values |= more
    elif group == "odo":
        if values["km"] is None:
            raise BadInput("Γράψε τα χιλιόμετρα.")
        values["grp"] = "odo"
    else:
        items = read_items(vehicle, group)
        values |= {"grp": group, "cost": scaled(request.form.get("cost"), 100, "Κόστος") or 0}
    warns = [w for w in (km_warning(vehicle["id"], values["date"], values["km"], entry["id"] if entry else 0), warn) if w]
    if warns and "sure" not in request.form:
        raise Unsure(" ".join(warns))
    if entry:
        db.update(conn(), "entries", entry["id"], values)
        conn().execute("DELETE FROM entry_items WHERE entry_id=?", (entry["id"],))
        eid = entry["id"]
    else:
        eid = db.insert(conn(), "entries", values | {"vehicle_id": vehicle["id"], "who": session["who"]})
    conn().executemany("INSERT INTO entry_items (entry_id, code, label) VALUES (?,?,?)", [(eid, *i) for i in items])
    gone = photos.attach(eid, photos.submitted(eid))
    conn().commit()
    photos.remove(gone)
    return eid, items


class Unsure(Exception):
    """Κάτι μοιάζει λάθος: ζητά επιβεβαίωση."""


def _until(value: str | None) -> str | None:
    """Λήξη που γράφει το ίδιο το έγγραφο: πιο σίγουρη από τον υπολογισμό."""
    try:
        return day(value)
    except BadInput:
        return None


def _form(vehicle, group: str, entry=None):
    fuel = entry["fuel"] if entry else request.values.get("fuel") or vehicle["fuel1"]
    if group == "fuel" and fuel not in ((entry["fuel"],) if entry else (vehicle["fuel1"], vehicle["fuel2"])):
        abort(404)
    error = warning = None
    if request.method == "POST":
        try:
            photos.receive(entry["id"] if entry else 0)
            eid, items = _save(vehicle, group, entry, fuel)
            flash("Αποθηκεύτηκε.")
            if items and not entry and group in ("service", "legal"):
                for r in tasks.renew(conn(), vehicle, eid, _until(request.form.get("expires"))):
                    if r["old"] and r["new"]:
                        flash(f"{r['label']}: η υπενθύμιση για {gr_date(r['old'])} καταργήθηκε. Επόμενη: {gr_date(r['new'])}.")
                conn().commit()
                return redirect(url_for("forms.following", vid=vehicle["id"], eid=eid,
                                        until=request.form.get("expires") or None))
            return redirect(url_for("main.home" if not entry else "main.history", vid=vehicle["id"]))
        except (BadInput, scan.ScanError) as exc:
            error = str(exc)
        except Unsure as exc:
            warning = str(exc)
    values, picked, extra = _values(vehicle, entry, group, fuel)
    names = photos.submitted(entry["id"] if entry else 0) if request.method == "POST" else (
        photos.of_entry(entry["id"]) if entry else [])
    return show(vehicle, group, fuel, values, picked, extra, names, entry=entry, error=error,
                warning=warning), 400 if error else 200


def show(vehicle, group, fuel, values, picked, extra, names, **more):
    """Η φόρμα καταχώρισης: κενή, για διόρθωση, ή προσυμπληρωμένη από φωτογραφία."""
    return render_template("entry.html", group=group, fuel=fuel, v=values, picked=picked, extra=extra, photos=names,
                           today=date.today().isoformat(), known_km=tasks.current_km(conn(), vehicle), **more)


def _values(vehicle, entry, group, fuel):
    """Τι δείχνει η φόρμα: ό,τι μόλις έστειλε ο χρήστης, αλλιώς η καταχώριση, αλλιώς κενά."""
    if request.method == "POST":
        return request.form, request.form.getlist("item"), request.form.get("extra", "")
    if entry:
        values = dict(entry) | {"qty": plain(entry["qty"], 1000, 2 if (entry["qty"] or 0) % 10 == 0 else 3),
                                "price": plain(entry["price"], 1000, 3), "cost": plain(entry["cost"], 100, 2)}
        rows = conn().execute("SELECT * FROM entry_items WHERE entry_id=? ORDER BY rowid", (entry["id"],)).fetchall()
        return ({k: "" if x is None else x for k, x in values.items()}, [r["code"] for r in rows if r["code"]],
                ", ".join(r["label"] for r in rows if not r["code"]))
    last = conn().execute("SELECT product FROM entries WHERE vehicle_id=? AND fuel=? ORDER BY date DESC, id DESC",
                          (vehicle["id"], fuel)).fetchone() if group == "fuel" else None
    item = request.args.get("item", "")
    return {"product": last["product"] if last else "", "full": 1}, [item], request.args.get("extra", "")[:80]


@bp.route("/v/<int:vid>/new/<group>", methods=["GET", "POST"])
def new(vid: int, group: str):
    if group not in (*GROUPS, "fuel", "odo"):
        abort(404)
    return _form(vehicle_or_404(vid), group)


def _entry(vid: int, eid: int):
    return conn().execute("SELECT * FROM entries WHERE id=? AND vehicle_id=?", (eid, vid)).fetchone() or abort(404)


@bp.route("/v/<int:vid>/entry/<int:eid>", methods=["GET", "POST"])
def edit(vid: int, eid: int):
    vehicle, entry = vehicle_or_404(vid), _entry(vid, eid)
    return _form(vehicle, entry["grp"], entry)


@bp.post("/v/<int:vid>/entry/<int:eid>/delete")
def delete(vid: int, eid: int):
    vehicle_or_404(vid)
    _entry(vid, eid)
    if "sure" not in request.form:
        flash("Για διαγραφή, τσέκαρε πρώτα το «Ναι, διαγραφή».")
        return redirect(url_for("forms.edit", vid=vid, eid=eid))
    names = photos.of_entry(eid)
    tasks.undo(conn(), eid)
    conn().execute("DELETE FROM entries WHERE id=?", (eid,))
    conn().commit()
    photos.remove(names)
    flash("Η καταχώριση διαγράφηκε.")
    return redirect(url_for("main.history", vid=vid))


def _store_task(vid: int, row: dict, prefix: str) -> None:
    get = lambda name: request.form.get(f"{prefix}{name}")
    values = {"every_km": whole(get("every_km"), "Κάθε χλμ") or None,
              "every_months": whole(get("every_months"), "Κάθε μήνες", 240) or None,
              "next_km": whole(get("next_km"), "Επόμενα χλμ"), "next_date": day(get("next_date"), "Επόμενη ημερομηνία"),
              "confirmed": 1}
    if row.get("id"):
        db.update(conn(), "tasks", row["id"], values)
    elif values["next_km"] is not None or values["next_date"]:
        db.insert(conn(), "tasks", values | {"vehicle_id": vid, "code": row.get("code"), "label": row["label"]})


@bp.route("/v/<int:vid>/entry/<int:eid>/next", methods=["GET", "POST"])
def following(vid: int, eid: int):
    """Μετά από εργασία: πότε ξανά; Πρόταση που διορθώνεται με ό,τι είπε ο μηχανικός."""
    vehicle, entry = vehicle_or_404(vid), _entry(vid, eid)
    items = conn().execute("SELECT * FROM entry_items WHERE entry_id=? ORDER BY rowid", (eid,)).fetchall()
    km = entry["km"] if entry["km"] is not None else tasks.current_km(conn(), vehicle)
    rows, error, until = [], None, _until(request.args.get("until"))
    for i in items:  # όσες υπήρχαν τις έχει ήδη ανανεώσει το tasks.renew· οι υπόλοιπες είναι πρόταση
        task = conn().execute("SELECT * FROM tasks WHERE vehicle_id=? AND label=?", (vid, i["label"])).fetchone()
        rows.append(dict(task) if task else tasks.propose(conn(), vehicle, i["code"], i["label"], entry["date"], km))
    if until and len(rows) == 1 and entry["grp"] == "legal" and not rows[0]["id"]:
        rows[0]["next_date"] = until
    if request.method == "POST":
        try:
            for n, row in enumerate(rows):
                _store_task(vid, row, f"t{n}_")
            conn().commit()
            flash("Οι επόμενες ημερομηνίες αποθηκεύτηκαν.")
            return redirect(url_for("main.home", vid=vid))
        except BadInput as exc:
            conn().rollback()
            error = str(exc)
            rows = [r | {k: request.form.get(f"t{n}_{k}") for k in ("every_km", "every_months", "next_km", "next_date")}
                    for n, r in enumerate(rows)]
    return render_template("next.html", rows=rows, entry=entry, error=error), 400 if error else 200


@bp.route("/v/<int:vid>/tasks", methods=["GET", "POST"])
def reminders(vid: int):
    vehicle = vehicle_or_404(vid)
    if request.method == "POST":
        label = _text("label", 80)
        exists = conn().execute("SELECT 1 FROM tasks WHERE vehicle_id=? AND label=?", (vid, label)).fetchone()
        code = next((c for c, v in catalog.ITEMS.items() if v[0] == label), None)
        try:
            if not label or exists:
                raise BadInput("Υπάρχει ήδη αυτή η υπενθύμιση." if exists else "Γράψε τι να θυμίζει.")
            if not (request.form.get("next_km") or request.form.get("next_date")):
                raise BadInput("Βάλε επόμενα χιλιόμετρα ή ημερομηνία.")
            _store_task(vid, {"code": code, "label": label}, "")
            conn().commit()
            flash("Η υπενθύμιση μπήκε.")
        except BadInput as exc:
            flash(str(exc))
        return redirect(url_for("forms.reminders", vid=vid))
    names = [v[0] for v in catalog.ITEMS.values() if vehicle["kind"] in v[2] and v[1] != "other"]
    return render_template("tasks.html", tasks=tasks.listing(conn(), vehicle), names=names,
                           km=tasks.current_km(conn(), vehicle))


@bp.route("/v/<int:vid>/tasks/<int:tid>", methods=["GET", "POST"])
def task(vid: int, tid: int):
    vehicle_or_404(vid)
    row = conn().execute("SELECT * FROM tasks WHERE id=? AND vehicle_id=?", (tid, vid)).fetchone() or abort(404)
    row, error = dict(row), None
    if request.method == "POST":
        if "delete" in request.form:
            conn().execute("DELETE FROM tasks WHERE id=?", (tid,))
            conn().commit()
            flash("Η υπενθύμιση διαγράφηκε.")
            return redirect(url_for("forms.reminders", vid=vid))
        try:
            _store_task(vid, row, "t0_")
            conn().execute("UPDATE tasks SET entry_id=NULL WHERE id=?", (tid,))
            conn().commit()
            flash("Αποθηκεύτηκε.")
            return redirect(url_for("forms.reminders", vid=vid))
        except BadInput as exc:
            error = str(exc)
            row |= {k: request.form.get(f"t0_{k}") for k in ("every_km", "every_months", "next_km", "next_date")}
    return render_template("task.html", row=row, error=error), 400 if error else 200
