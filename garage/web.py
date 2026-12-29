"""Flask app: ασφάλεια, όνομα χρήστη ανά συσκευή, σελίδες ανάγνωσης. Χωρίς login: μόνο μέσω Tailscale."""
import hmac
import logging
import secrets
from datetime import date, timedelta
from pathlib import Path

from flask import Blueprint, Flask, abort, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.exceptions import HTTPException, SecurityError

from . import backup, catalog, charts, db, fmt, stats, tasks
from .config import data_dir, load_env

bp = Blueprint("main", __name__)
OPEN = {"main.health", "main.who", "static"}
HOSTS = [".ts.net", "localhost", "127.0.0.1"]  # τα υπόλοιπα στο .env: HOSTS=ip όνομα
MONTHS = ("Ιανουάριος", "Φεβρουάριος", "Μάρτιος", "Απρίλιος", "Μάιος", "Ιούνιος", "Ιούλιος", "Αύγουστος",
          "Σεπτέμβριος", "Οκτώβριος", "Νοέμβριος", "Δεκέμβριος")
HEADERS = {"Content-Security-Policy": "default-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
           "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin"}
MESSAGES = {400: "Το αίτημα δεν έγινε δεκτό. Ξαναφόρτωσε τη σελίδα και δοκίμασε πάλι.", 404: "Η σελίδα δεν υπάρχει.",
            413: "Οι φωτογραφίες είναι πολύ μεγάλες (έως 40 MB μαζί)."}


def conn():
    if "conn" not in g:
        g.conn = db.connect(current_app.config["DATA"])
    return g.conn


def vehicle_or_404(vid: int):
    row = conn().execute("SELECT * FROM vehicles WHERE id=?", (vid,)).fetchone()
    if row is None:
        abort(404)
    session["vehicle"] = vid
    g.vehicle = row
    return row


def csrf_token() -> str:
    return session.setdefault("csrf", secrets.token_urlsafe(32))


def _guard():
    if request.method == "POST":
        given, expected = request.form.get("csrf_token", ""), session.get("csrf", "")
        if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
            abort(400)
    if request.endpoint and request.endpoint not in OPEN and not session.get("who"):
        return redirect(url_for("main.who"))
    return None


def _headers(response):
    for key, value in HEADERS.items():
        response.headers.setdefault(key, value)
    if request.endpoint == "photos.view" and response.status_code in (200, 304):  # τυχαίο όνομα, δεν αλλάζει ποτέ περιεχόμενο
        response.headers["Cache-Control"] = "private, max-age=2592000, immutable"
    elif request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


def _error(exc):
    code = (exc.code or 500) if isinstance(exc, HTTPException) else 500
    if code == 500:
        logging.getLogger("garage").exception("Σφάλμα")
    if isinstance(exc, SecurityError):  # άγνωστο Host: δεν φτιάχνονται links, άρα σκέτο κείμενο
        return MESSAGES[400], 400, {"Content-Type": "text/plain; charset=utf-8"}
    return render_template("error.html", message=MESSAGES.get(code, "Κάτι πήγε στραβά. Δοκίμασε ξανά.")), code


def _context() -> dict:
    """Οχήματα για τον επιλογέα και το τρέχον (αν υπάρχει)."""
    if not session.get("who"):
        return {"vehicles": [], "vehicle": None}
    rows = conn().execute("SELECT * FROM vehicles WHERE archived=0 ORDER BY kind, id").fetchall()
    return {"vehicles": rows, "vehicle": g.get("vehicle")}


def create_app(data: Path | None = None) -> Flask:
    data = Path(data) if data else data_dir()
    db.init(data)
    app = Flask(__name__)
    key = data / "secret-key"
    if not key.exists():
        key.write_text(secrets.token_hex(32))
        key.chmod(0o600)
    env = load_env(data)
    app.config.update(DATA=data, SECRET_KEY=key.read_text().strip(), SESSION_COOKIE_NAME="garage",
                      SESSION_COOKIE_SAMESITE="Lax", PERMANENT_SESSION_LIFETIME=timedelta(days=400),
                      MAX_CONTENT_LENGTH=40 * 1024 * 1024, TRUSTED_HOSTS=env.get("HOSTS", "").split() or HOSTS)
    for name in ("eur", "km", "milli", "gr_date", "plain", "number"):
        app.jinja_env.filters[name] = getattr(fmt, name)
    app.jinja_env.globals.update(csrf_token=csrf_token, catalog=catalog)
    app.before_request(_guard)
    app.after_request(_headers)
    app.context_processor(_context)
    app.register_error_handler(Exception, _error)
    app.teardown_appcontext(lambda exc: g.pop("conn").close() if "conn" in g else None)
    from . import forms, photos, trip, vehicles
    for blueprint in (bp, forms.bp, photos.bp, trip.bp, vehicles.bp):
        app.register_blueprint(blueprint)
    return app


@bp.get("/health")
def health():
    return "ok"


@bp.route("/who", methods=["GET", "POST"])
def who():
    """Ποιος γράφει από αυτή τη συσκευή. Δεν είναι κωδικός, μόνο όνομα στις καταχωρίσεις."""
    if request.method == "POST":
        name = " ".join(request.form.get("name", "").split())[:30]
        if name:
            session.permanent = True
            session["who"] = name
            return redirect(url_for("main.index"))
        flash("Γράψε ένα όνομα.")
    names = [r[0] for r in conn().execute("SELECT DISTINCT who FROM entries WHERE who IS NOT NULL ORDER BY who")]
    return render_template("who.html", names=names)


@bp.get("/")
def index():
    rows = conn().execute("SELECT id FROM vehicles WHERE archived=0 ORDER BY kind, id").fetchall()
    if not rows:
        return redirect(url_for("vehicles.new"))
    ids = [r["id"] for r in rows]
    last = session.get("vehicle")
    return redirect(url_for("main.home", vid=last if last in ids else ids[0]))


def entries_with_items(vid: int, limit: int = -1) -> list[dict]:
    rows = conn().execute("SELECT * FROM entries WHERE vehicle_id=? ORDER BY date DESC, COALESCE(km,0) DESC, id DESC "
                          "LIMIT ?", (vid, limit)).fetchall()
    return [dict(r) | {"items": [i["label"] for i in conn().execute(
        "SELECT label FROM entry_items WHERE entry_id=? ORDER BY rowid", (r["id"],))],
        "photos": conn().execute("SELECT COUNT(*) FROM entry_photos WHERE entry_id=?", (r["id"],)).fetchone()[0]}
        for r in rows]


@bp.get("/v/<int:vid>")
def home(vid: int):
    from .photos import cover
    vehicle = vehicle_or_404(vid)
    fuels = stats.by_fuel(conn(), vehicle)
    todo = tasks.listing(conn(), vehicle)
    return render_template("home.html", cover=cover(vid), km=tasks.current_km(conn(), vehicle), fuels=fuels, rising=stats.rising,
                           year=date.today().year, costs=stats.costs(conn(), vehicle, date.today().year),
                           urgent=[t for t in todo if t["state"] in ("late", "soon")],
                           unset=sum(t["state"] == "unset" for t in todo), recent=entries_with_items(vid, 5),
                           backup_age=backup.age_days(current_app.config["DATA"]))


@bp.get("/v/<int:vid>/history")
def history(vid: int):
    vehicle = vehicle_or_404(vid)
    per = {}
    for fuel in stats.by_fuel(conn(), vehicle).values():
        per |= fuel["per"]
    group = request.args.get("grp", "")
    rows = [e for e in entries_with_items(vid) if not group or e["grp"] == group]
    months = []
    for row in rows:
        if not months or months[-1]["key"] != row["date"][:7]:
            months.append({"key": row["date"][:7], "name": f"{MONTHS[int(row['date'][5:7]) - 1]} {row['date'][:4]}",
                           "rows": [], "total": 0})
        months[-1]["rows"].append(row)
        months[-1]["total"] += row["cost"]
    return render_template("history.html", months=months, per=per, group=group)


@bp.get("/v/<int:vid>/stats")
def statistics(vid: int):
    vehicle = vehicle_or_404(vid)
    found = stats.years(conn(), vehicle)
    year = request.args.get("year", type=int)
    year = year if year in found else None if request.args.get("year") == "all" else found[0]
    data = stats.costs(conn(), vehicle, year)
    fuels = stats.by_fuel(conn(), vehicle)
    lines = {}
    for fuel in fuels.values():
        points = [(r["date"], fuel["per"][r["id"]]) for r in fuel["rows"] if r["id"] in fuel["per"]]
        lines[fuel["name"]] = charts.line(points[-24:], f"{fuel['unit']}/100 χλμ")
    return render_template("stats.html", years=found, year=year, costs=data, fuels=fuels, lines=lines,
                           bars=charts.bars(data["months"]) if year else None)
