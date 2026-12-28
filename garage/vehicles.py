"""Οχήματα: νέο (και από φωτογραφία άδειας), επεξεργασία, απόσυρση."""
from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for

from . import catalog, db, scan, tasks
from .fmt import BadInput, day, whole
from .web import conn, vehicle_or_404

bp = Blueprint("vehicles", __name__)


def _read() -> dict:
    get = lambda name, limit=60: request.form.get(name, "").strip()[:limit] or None
    values = {k: get(k) for k in ("name", "plate", "make", "model", "vin")}
    values["name"] = values["name"] or " ".join(filter(None, (values["make"], values["model"]))) or values["plate"]
    if not values["name"]:
        raise BadInput("Γράψε ένα όνομα, π.χ. «Το αμάξι».")
    fuel1, fuel2 = get("fuel1"), get("fuel2")
    if fuel1 not in catalog.FUELS:
        raise BadInput("Διάλεξε καύσιμο.")
    values |= {"kind": "moto" if get("kind") == "moto" else "car", "fuel1": fuel1,
               "fuel2": fuel2 if fuel2 in catalog.FUELS and fuel2 != fuel1 else None,
               "first_reg": day(get("first_reg"), "Πρώτη άδεια", future=False),
               "cc": whole(get("cc"), "Κυβικά", 20000), "kw": whole(get("kw"), "Ισχύς", 1500),
               "co2": whole(get("co2"), "CO2", 1000), "start_km": whole(get("start_km"), "Χιλιόμετρα") or 0}
    return values


@bp.route("/vehicles/new", methods=["GET", "POST"])
def new():
    error = None
    if request.method == "POST":
        try:
            vid = db.insert(conn(), "vehicles", _read())
            tasks.seed(conn(), conn().execute("SELECT * FROM vehicles WHERE id=?", (vid,)).fetchone())
            conn().commit()
            flash("Το όχημα μπήκε. Έλεγξε τώρα τις υπενθυμίσεις του.")
            return redirect(url_for("forms.reminders", vid=vid))
        except BadInput as exc:
            error = str(exc)
    return render_template("vehicle.html", v=request.form, check=[], error=error, editing=False), 400 if error else 200


@bp.post("/vehicles/scan")
def scan_licence():
    """Διαβάζει την άδεια και ΜΟΝΟ προσυμπληρώνει τη φόρμα. Τίποτα δεν αποθηκεύεται εδώ."""
    photos = [f.read() for f in request.files.getlist("photo") if f.filename][:scan.MAX_PHOTOS]
    try:
        if not photos:
            raise scan.ScanError("Διάλεξε ή βγάλε μια φωτογραφία της άδειας.")
        got = scan.read_licence(photos, current_app.config["DATA"])
    except scan.ScanError as exc:
        return render_template("vehicle.html", v={}, check=[], error=str(exc), editing=False), 400
    return render_template("vehicle.html", v=got["values"], check=got["check"], scanned=True, error=None, editing=False)


@bp.route("/v/<int:vid>/edit", methods=["GET", "POST"])
def edit(vid: int):
    row, error = vehicle_or_404(vid), None
    if request.method == "POST":
        try:
            db.update(conn(), "vehicles", vid, _read() | {"archived": int("archived" in request.form)})
            conn().commit()
            flash("Αποθηκεύτηκε.")
            return redirect(url_for("main.index"))
        except BadInput as exc:
            error = str(exc)
    values = request.form if error else {k: "" if row[k] is None else row[k] for k in row.keys()}
    hidden = conn().execute("SELECT * FROM vehicles WHERE archived=1 AND id<>?", (vid,)).fetchall()
    return render_template("vehicle.html", v=values, check=[], error=error, editing=True, hidden=hidden), 400 if error else 200
