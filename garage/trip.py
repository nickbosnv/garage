"""Υπολογιστής ταξιδιού: διαδρομές (Valhalla), διόδια από τη γεωμετρία της διαδρομής, καύσιμα από τα στοιχεία του οχήματος.
Προς τα έξω φεύγουν μόνο τα ονόματα/συντεταγμένες των σημείων, ποτέ στοιχεία οχήματος."""
import json
import math
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pypdfium2
from flask import Blueprint, abort, current_app, jsonify, make_response, render_template, request, session

from . import catalog, scan, stats
from .fmt import BadInput, plain, scaled, whole
from .web import HEADERS, conn, vehicle_or_404

bp = Blueprint("trip", __name__)
ROUTER, PLACES, BULLETIN = "https://valhalla1.openstreetmap.de/route", "https://photon.komoot.io/", "https://www.fuelprices.gr/"
TOWNS = json.loads((Path(__file__).parent / "places.json").read_text(encoding="utf-8"))["places"]
STATIONS = json.loads((Path(__file__).parent / "tolls.json").read_text(encoding="utf-8"))["stations"]
CELL, MAIN_M, SIDE_M = 0.02, 40, 5  # ο πλευρικός μετρά μόνο αν η διαδρομή περνά πάνω από τη ράμπα του
GUESS = {"car": {"kWh": 180, "L": 70, "kg": 45}, "moto": {"kWh": 60, "L": 40, "kg": 25}}  # δέκατα ανά 100 χλμ
CSP = HEADERS["Content-Security-Policy"] + "; img-src 'self' data: https://tile.openstreetmap.org"


class TripError(RuntimeError):
    """Μήνυμα για τον χρήστη."""


def fetch(url: str, body: dict | None = None, timeout: float = 25) -> bytes:
    req = urllib.request.Request(url, json.dumps(body).encode() if body else None,
                                 {"User-Agent": "garage-trip/1.0", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(12_000_000)


# --- Τοποθεσίες ---
def bare(text: str) -> str:
    """Χωρίς τόνους και κεφαλαία, με σ στη θέση του ς."""
    plain_text = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")
    return " ".join(plain_text.replace("ς", "σ").split())


def towns(query: str, limit: int) -> list[dict]:
    """Ελληνικές πόλεις και νησιά από τοπική λίστα: άμεσα και χωρίς τόνους."""
    q = bare(query)
    hits = [t for t in TOWNS if bare(t[0]).startswith(q)]
    hits.sort(key=lambda t: bare(t[0]) != q)
    return [{"name": n, "area": area, "ll": f"{lat:.5f},{lon:.5f}"} for n, area, lat, lon in hits[:limit]]


def describe(p: dict) -> tuple[str, list[str]]:
    """(όνομα ή διεύθυνση, περιοχές) από ένα αποτέλεσμα του Photon."""
    name = p.get("name") or " ".join(filter(None, (p.get("street"), p.get("housenumber"))))
    return name, [re.sub(r"^(Δημοτική|Περιφερειακή|Μητροπολιτική) Ενότητα ", "", x) for x in
                  (p.get("city"), p.get("county") or p.get("state"), p.get("country")) if x and x != name and x != "Ελλάς"]


def places(query: str, limit: int = 6, exact: bool = False) -> list[dict]:
    """Προτάσεις. exact: ο χρήστης δεν διάλεξε από τη λίστα, άρα πόλη μόνο αν γράφτηκε ολόκληρη."""
    out = [t for t in towns(query, 3) if not exact or bare(t["name"]) == bare(query)]
    if exact and out:
        return out
    url = PLACES + "api/?" + urllib.parse.urlencode({"q": query, "limit": limit, "lat": 38.6, "lon": 23.0, "zoom": 6, "location_bias_scale": 0.4})
    try:
        found = json.loads(fetch(url, timeout=8))["features"]
    except (OSError, ValueError, KeyError):
        if out:
            return out
        raise TripError("Η αναζήτηση τοποθεσιών δεν απαντά. Δοκίμασε σε λίγο.") from None
    found.sort(key=lambda f: f["properties"].get("osm_key") != "place")
    for f in found:
        (lon, lat), (name, area) = f["geometry"]["coordinates"], describe(f["properties"])
        near = any(o["name"] == name and math.dist((lat, lon), map(float, o["ll"].split(","))) < 0.1 for o in out)
        if name and not near:
            out.append({"name": name[:80], "area": ", ".join(dict.fromkeys(area))[:120], "ll": f"{lat:.5f},{lon:.5f}"})
    return out[:limit]


def point(name: str) -> dict | None:
    """Σημείο της φόρμας: ό,τι διαλέχτηκε από τη λίστα, αλλιώς το πρώτο αποτέλεσμα για το κείμενο."""
    text, ll = request.args.get(name, "").strip()[:80], request.args.get(f"{name}_ll", "")
    if not text:
        return None
    match = re.fullmatch(r"(-?\d{1,2}\.\d{1,7}),(-?\d{1,3}\.\d{1,7})", ll)
    if not match:
        found = places(text, exact=True)
        if not found:
            raise TripError(f"Δεν βρέθηκε το «{text}». Γράψε το αλλιώς ή διάλεξε από τη λίστα.")
        text, ll = found[0]["name"], found[0]["ll"]
    lat, lon = map(float, ll.split(","))
    return {"name": text, "ll": ll, "lat": lat, "lon": lon}


# --- Διαδρομές ---
def decode(shape: str) -> list[tuple[float, float]]:
    """Polyline με 6 δεκαδικά."""
    out, i, lat, lon = [], 0, 0, 0
    while i < len(shape):
        step = []
        for _ in range(2):
            shift = value = 0
            while True:
                byte = ord(shape[i]) - 63
                i += 1
                value |= (byte & 31) << shift
                shift += 5
                if byte < 32:
                    break
            step.append(~(value >> 1) if value & 1 else value >> 1)
        lat, lon = lat + step[0], lon + step[1]
        out.append((lat / 1e6, lon / 1e6))
    return out


def metres(p, a, b) -> float:
    """Απόσταση σημείου p από το τμήμα a-b."""
    k = 111_320 * math.cos(math.radians(p[0]))
    ax, ay, bx, by = (a[1] - p[1]) * k, (a[0] - p[0]) * 111_320, (b[1] - p[1]) * k, (b[0] - p[0]) * 111_320
    dx, dy = bx - ax, by - ay
    t = max(0, min(1, -(ax * dx + ay * dy) / (dx * dx + dy * dy))) if dx or dy else 0
    return math.hypot(ax + t * dx, ay + t * dy)


def thin(line: list, limit: float = 25) -> list:
    """Λιγότερα σημεία για τον χάρτη (Douglas-Peucker, χωρίς αναδρομή)."""
    keep, stack = {0, len(line) - 1}, [(0, len(line) - 1)]
    while stack:
        a, b = stack.pop()
        far, at = max(((metres(line[i], line[a], line[b]), i) for i in range(a + 1, b)), default=(0, 0))
        if far > limit:
            keep.add(at)
            stack += [(a, at), (at, b)]
    return [[round(x, 5) for x in line[i]] for i in sorted(keep)]


def _cells(lat: float, lon: float):
    y, x = int(lat // CELL), int(lon // CELL)
    return [(y + i, x + j) for i in (-1, 0, 1) for j in (-1, 0, 1)]


GRID: dict = {}
for _n, _s in enumerate(STATIONS):
    for _p in _s["points"]:
        for _c in _cells(*_p):
            GRID.setdefault(_c, []).append((_n, tuple(_p), SIDE_M if _s["side"] else MAIN_M))


def tolls(line: list, kind: str, today: date) -> list[dict]:
    """Οι σταθμοί που περνά η διαδρομή, με τη σειρά, και η τιμή που ισχύει φέτος (ή η τελευταία γνωστή)."""
    hit: dict[int, tuple] = {}
    for a, b in zip(line, line[1:]):
        for n, p, limit in GRID.get((int(a[0] // CELL), int(a[1] // CELL)), ()):
            if n not in hit and metres(p, a, b) <= limit:
                hit[n] = p
    out = []
    for n, p in hit.items():
        s = STATIONS[n]
        years = sorted(s["prices"])
        year = max((y for y in years if int(y) <= today.year), default=years[0])
        out.append({"name": s["name"], "cost": s["prices"][year][0 if kind == "moto" else 1], "year": int(year), "at": p})
    return out


def routes(points: list[dict], kind: str, today: date) -> list[dict]:
    """Έως 3 διαδρομές και μία που αποφεύγει τα διόδια, η πιο γρήγορη πρώτη."""
    costing = "motorcycle" if kind == "moto" else "auto"
    ask = {"locations": [{"lat": p["lat"], "lon": p["lon"]} for p in points], "costing": costing, "directions_type": "none"}
    free = ask | {"costing_options": {costing: {"use_tolls": 0, "use_ferry": 0}}}  # όχι exclude_tolls: βγάζει παράλογους γύρους ή πλοία

    def get(body):
        try:
            got = json.loads(fetch(ROUTER, body))
            return [got["trip"], *(x["trip"] for x in got.get("alternates") or [])]
        except urllib.error.HTTPError as exc:
            return [] if exc.code == 400 else None  # 400 = δεν υπάρχει δρόμος
        except (OSError, ValueError, KeyError):
            return None

    with ThreadPoolExecutor(2) as pool:
        main, without = pool.map(get, (ask | ({"alternates": 2} if len(points) == 2 else {}), free))
    if main is None:
        raise TripError("Η υπηρεσία διαδρομών δεν απαντά. Δοκίμασε σε λίγο.")
    if not main:
        raise TripError("Δεν βρέθηκε δρόμος ανάμεσα σε αυτά τα σημεία.")
    abroad = any(not (34.5 < p["lat"] < 41.8 and 19.3 < p["lon"] < 28.3) for p in points)
    out = []
    for trip in main + (without or []):
        total = trip["summary"]
        if any(abs(r["km"] - total["length"]) < 1 and abs(r["seconds"] - total["time"]) < 120 for r in out):
            continue
        line = [p for leg in trip["legs"] for p in decode(leg["shape"])]
        paid = tolls(line, kind, today) if total.get("has_toll") else []
        out.append({"km": total["length"], "seconds": total["time"], "ferry": total.get("has_ferry"), "tolls": paid,
                    "unknown": bool(total.get("has_toll")) and not paid and abroad, "line": thin(line)})
    return sorted(out, key=lambda r: r["seconds"])


def price_up(found: list[dict], use: int, price: int, people: int, both: bool) -> list[dict]:
    """use: δέκατα μονάδας ανά 100 χλμ, price: χιλιοστά €. Κόστη σε λεπτά."""
    times = 2 if both else 1
    for r in found:
        r["qty"] = r["km"] * times * use / 1000
        r["fuel"] = round(r["qty"] * price / 10)
        r["toll"] = sum(t["cost"] for t in r["tolls"]) * times
        r["total"] = r["fuel"] + r["toll"]
        r["each"] = round(r["total"] / people)
        minutes = round(r["seconds"] / 60) * times
        r["time"] = f"{minutes // 60} ώ. {minutes % 60} λ." if minutes >= 60 else f"{minutes} λεπτά"
        r["km"] = round(r["km"] * times)
        r["old"] = sorted({t["year"] for t in r["tolls"]})[:1]
    cheap, least = min(found, key=lambda r: r["total"]), min(found, key=lambda r: r["toll"])
    for n, r in enumerate(found):
        names = [x for x, ok in (("Πιο γρήγορη", n == 0), ("Πιο φθηνή", r is cheap),
                                 ("Χωρίς διόδια", not r["tolls"] and not r["unknown"]),
                                 ("Με λιγότερα διόδια", r is least and n and r["tolls"])) if ok]
        r["label"] = ", ".join([names[0], *(x.lower() for x in names[1:])]) if names else "Εναλλακτική"
    return found


# --- Τιμή καυσίμου ---
def bulletin(data: Path) -> dict:
    """Μέσες τιμές χώρας από το Παρατηρητήριο: {date, 95, 100, diesel, lpg}. Κρατιέται 12 ώρες, η αποτυχία μισή ώρα."""
    path = data / "fuel-prices.json"
    try:
        old = json.loads(path.read_text())
    except (OSError, ValueError):
        old = {"checked": 0}
    if time.time() < old["checked"]:
        return old
    new = old | {"checked": time.time() + 1800}
    try:
        page = fetch(BULLETIN + "deltia_d.view", timeout=8).decode("utf-8", "ignore")
        files = re.findall(r"IMERISIO_DELTIO_PANELLINIO_(\d\d)_(\d\d)_(\d{4})\.pdf", page)
        day, month, year = max(files, key=lambda x: x[::-1])
        got = parse_bulletin(fetch(f"{BULLETIN}files/deltia/IMERISIO_DELTIO_PANELLINIO_{day}_{month}_{year}.pdf", timeout=10))
        if got:
            new = got | {"date": f"{year}-{month}-{day}", "checked": time.time() + 12 * 3600}
    except (OSError, ValueError, pypdfium2.PdfiumError):
        pass
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(new))
    tmp.replace(path)
    return new


def parse_bulletin(raw: bytes) -> dict[str, int]:
    with scan.PDF_LOCK:
        pdf = pypdfium2.PdfDocument(raw)
        try:
            text = "\n".join(pdf[i].get_textpage().get_text_range() for i in range(len(pdf)))
        finally:
            pdf.close()
    names = {"95": r"Αμόλυβδη 95", "100": r"Αμόλυβδη 100", "diesel": r"Diesel Κίνησης", "lpg": r"Υγραέριο κίνησης"}
    out = {}
    for key, name in names.items():
        match = re.search(name + r"[^\n]*?\s(\d),(\d{3})\s*$", text, re.M)
        if match and 300 < int(match[1] + match[2]) < 5000:
            out[key] = int(match[1] + match[2])
    return out


def fuel_facts(vehicle, fuel: str) -> dict:
    """Κατανάλωση και τιμές που ξέρουμε για το καύσιμο: μετρημένη ή εκτίμηση, τελευταίο γέμισμα, σημερινή μέση τιμή."""
    unit = catalog.FUELS[fuel][1]
    avg = stats.by_fuel(conn(), vehicle)[fuel]["avg"]
    last = conn().execute("SELECT date, price, product FROM entries WHERE vehicle_id=? AND grp='fuel' AND fuel=? AND price>0 "
                          "ORDER BY date DESC, id DESC", (vehicle["id"], fuel)).fetchone()
    key = {"petrol": "100" if last and "100" in (last["product"] or "") else "95"}.get(fuel, fuel)
    news = bulletin(current_app.config["DATA"]) if fuel in ("petrol", "diesel", "lpg") else {}
    return {"unit": unit, "measured": avg is not None, "use": round(avg * 10) if avg else GUESS[vehicle["kind"]][unit], "last": last,
            "today": {"price": news[key], "date": news["date"]} if key in news else None}


# --- Σελίδες ---
@bp.get("/trip/places")
def suggest():
    query = request.args.get("q", "").strip()[:80]
    try:
        return jsonify(places(query) if len(query) >= 3 else [])
    except TripError:
        return jsonify([])


@bp.get("/trip/here")
def here():
    """Όνομα για το σημείο που πατήθηκε στον χάρτη. Χωρίς απάντηση, το σημείο δουλεύει και ανώνυμο."""
    lat, lon = request.args.get("lat", type=float), request.args.get("lon", type=float)
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):  # κόβει και το nan
        abort(400)
    try:
        found = json.loads(fetch(f"{PLACES}reverse?lat={lat:.5f}&lon={lon:.5f}&limit=1", timeout=8))["features"]
        name, area = describe(found[0]["properties"])
        name = ", ".join(filter(None, (name, *area[:1])))
    except (OSError, ValueError, KeyError, IndexError):
        name = ""
    return jsonify(name=name[:80] or "Σημείο στον χάρτη")


@bp.get("/v/<int:vid>/trip")
def plan(vid: int):
    vehicle = vehicle_or_404(vid)
    own = [f for f in (vehicle["fuel1"], vehicle["fuel2"]) if f]
    fuel = request.args.get("fuel") if request.args.get("fuel") in own else own[0]
    facts, form = fuel_facts(vehicle, fuel), request.args.to_dict()
    form.setdefault("use", plain(facts["use"], 10, 1))
    if "from" not in form and session.get("trip_from"):
        form["from"], form["from_ll"] = session["trip_from"]
    src = form.get("src") if form.get("src") in ("last", "today") and facts[form["src"]] else "last" if facts["last"] else "today"
    found, error, price, people = [], None, None, 1
    if request.args.get("from") or request.args.get("to"):
        try:
            use = scaled(form["use"], 10, "Κατανάλωση")
            if not use or use > 1000:
                raise BadInput("Γράψε την κατανάλωση ανά 100 χλμ.")
            people = whole(form.get("people"), "Άτομα", 60) or 1
            price = scaled(form.get("price"), 1000, "Τιμή") or (facts[src]["price"] if facts[src] else None)
            if not price or price > 20_000:
                raise BadInput("Γράψε την τιμή του καυσίμου.")
            spots = {k: point(k) for k in ("from", "stop", "to")}
            if not spots["from"] or not spots["to"]:
                raise BadInput("Γράψε από πού ξεκινάς και πού πας.")
            for key, spot in spots.items():
                if spot:
                    form[key], form[f"{key}_ll"] = spot["name"], spot["ll"]
            session["trip_from"] = [spots["from"]["name"], spots["from"]["ll"]]
            found = price_up(routes([s for s in spots.values() if s], vehicle["kind"], date.today()), use, price, people, "both" in form)
        except (BadInput, TripError) as exc:
            error = str(exc)
    shown = {"lines": [r["line"] for r in found], "tolls": [[[*t["at"], t["name"]] for t in r["tolls"]] for r in found]}
    page = make_response(render_template("trip.html", f=form, fuels=own, fuel=fuel, facts=facts, src=src, routes=found, error=error,
                                         price=price, people=people, shown=json.dumps(shown), year=date.today().year), 400 if error else 200)
    page.headers["Content-Security-Policy"] = CSP
    return page
