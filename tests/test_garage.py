import json
import re
from datetime import date, datetime, timedelta

import pytest

from garage import alerts, ask, backup, bot, db, fmt, photos, scan, stats, tasks, telegram, trip
from garage.web import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path)
    c = app.test_client()
    c.data = tmp_path
    post(c, "/who", name="Άλφα")
    return c


def post(c, url, **form):
    with c.session_transaction() as s:
        s.setdefault("csrf", "t")
        token = s["csrf"]
    return c.post(url, data=form | {"csrf_token": token})


def make(c, **over):
    form = {"kind": "car", "name": "Δοκιμή", "fuel1": "petrol", "first_reg": "2020-03-15", "start_km": "10.000"} | over
    assert post(c, "/vehicles/new", **form).status_code == 302
    conn = db.connect(c.data)
    return conn, conn.execute("SELECT * FROM vehicles ORDER BY id DESC").fetchone()


def fill(c, vid, days_ago, km, qty, **over):
    when = (date.today() - timedelta(days=days_ago)).isoformat()
    return post(c, f"/v/{vid}/new/fuel", **({"date": when, "km": str(km), "qty": qty, "price": "1,800", "full": "on"} | over))


def test_numbers():
    assert fmt.scaled("1.234,56", 100, "x") == 123456
    assert fmt.scaled("1.789", 1000, "x") == 1789
    assert fmt.scaled("1,789", 1000, "x") == 1789
    assert fmt.whole("123.456", "x") == 123456
    for bad in ("-3", "abc", "1,2,3", "nan"):
        with pytest.raises(fmt.BadInput):
            fmt.scaled(bad, 100, "x")
    assert fmt.eur(123456) == "1.234,56 €"
    assert fmt.add_months(date(2024, 2, 29), 12) == date(2025, 2, 28)


def test_consumption_and_partial_fill(client):
    conn, v = make(client)
    fill(client, v["id"], 30, 10000, "40")
    r = post(client, f"/v/{v['id']}/new/fuel", date=(date.today() - timedelta(days=20)).isoformat(), km="10200", qty="10", price="1,8")
    assert r.status_code == 302
    fill(client, v["id"], 10, 10500, "20")
    fuel = stats.by_fuel(conn, v)["petrol"]
    assert fuel["avg"] == pytest.approx(6.0) and fuel["last"] == pytest.approx(6.0) and len(fuel["per"]) == 1
    fill(client, v["id"], 5, 11500, "30", missed="on")
    fill(client, v["id"], 1, 12000, "40")
    fuel = stats.by_fuel(conn, v)["petrol"]
    assert fuel["last"] == pytest.approx(8.0) and fuel["avg"] == pytest.approx(7.0)


def test_electric_same_level(client):
    conn, v = make(client, fuel1="electric")
    for ago, km, qty, to in ((9, 10000, "30", 80), (6, 10100, "10", 60), (3, 10300, "50", 80)):
        post(client, f"/v/{v['id']}/new/fuel", date=(date.today() - timedelta(days=ago)).isoformat(), km=str(km),
             qty=qty, price="0,15", pct_to=str(to))
    fuel = stats.by_fuel(conn, v)["electric"]
    assert fuel["avg"] == pytest.approx(20.0)
    assert "kek" not in [t["code"] for t in tasks.listing(conn, v)]


def test_two_of_three_and_warnings(client):
    conn, v = make(client)
    fill(client, v["id"], 3, 10100, "", cost="36,00")
    row = conn.execute("SELECT * FROM entries").fetchone()
    assert (row["qty"], row["cost"], row["who"]) == (20000, 3600, "Άλφα")
    r = fill(client, v["id"], 1, 9000, "10")
    assert r.status_code == 200 and "προηγούμενη ημερομηνία" in r.text
    assert fill(client, v["id"], 1, 9000, "10", sure="on").status_code == 302
    r = fill(client, v["id"], 0, 10200, "10", cost="50")
    assert "δεν βγάζει το σύνολο" in r.text
    assert fill(client, v["id"], 0, 10200, "").status_code == 400
    assert fill(client, v["id"], -2, 10200, "10").status_code == 400


def test_service_proposal_is_editable(client):
    conn, v = make(client)
    today = date.today()
    r = post(client, f"/v/{v['id']}/new/service", date=today.isoformat(), km="20000", item="oil", extra="Λάμπα", cost="120")
    page = client.get(r.location).text
    assert 'value="35000"' in page and "Λάμπα" in page
    post(client, r.location, t0_next_km="30.000", t0_every_km="10000", t0_every_months="12", t0_next_date="")
    oil = next(t for t in tasks.listing(conn, v) if t["code"] == "oil")
    assert (oil["next_km"], oil["every_km"], oil["confirmed"]) == (30000, 10000, 1)
    assert tasks.propose(conn, v, "oil", oil["label"], today.isoformat(), 30000)["next_km"] == 40000


def test_legal_dates_and_status():
    today = date(2026, 12, 28)
    got = tasks.legal_dates("2020-03-15", today)
    assert got == {"tax": "2026-12-31", "kek": "2027-03-15", "kteo": "2028-03-15"}
    assert tasks.legal_dates("2025-06-01", today)["kteo"] == "2029-06-01"
    status = lambda km, when, now, kind: tasks.status({"next_km": km, "next_date": when}, now, kind, today)["state"]
    assert status(10000, None, 9000, "car") == "soon" and status(10000, None, 9000, "moto") == "ok"
    assert status(None, "2026-12-27", 0, "car") == "late" and status(None, "2027-01-27", 0, "car") == "soon"
    assert status(10000, "2030-01-01", 10000, "car") == "late" and status(None, None, 0, "car") == "unset"


def test_early_tax_payment_keeps_deadline(client):
    conn, v = make(client)
    conn.execute("UPDATE tasks SET next_date='2026-12-31' WHERE code='tax'")
    conn.commit()
    assert tasks.propose(conn, v, "tax", "Τέλη κυκλοφορίας", "2026-12-02", None)["next_date"] == "2027-12-31"


def test_edit_delete_and_isolation(client):
    conn, a = make(client)
    _, b = make(client, name="Δεύτερο", kind="moto")
    fill(client, a["id"], 1, 10100, "10")
    eid = conn.execute("SELECT id FROM entries").fetchone()[0]
    assert client.get(f"/v/{b['id']}/entry/{eid}").status_code == 404
    assert 'value="10,00"' in client.get(f"/v/{a['id']}/entry/{eid}").text
    post(client, f"/v/{a['id']}/entry/{eid}/delete")
    assert conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0] == 1
    post(client, f"/v/{a['id']}/entry/{eid}/delete", sure="on")
    assert conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0] == 0


def test_pages_render(client):
    conn, v = make(client, fuel2="lpg")
    for ago, km in ((40, 10000), (30, 10500), (20, 11000), (10, 11500)):
        fill(client, v["id"], ago, km, "30")
    post(client, f"/v/{v['id']}/new/legal", item="insurance", cost="200", km="")
    for path in ("", "/history", "/history?grp=fuel", "/stats", "/stats?year=all", "/tasks", "/edit", "/new/fuel?fuel=lpg",
                 "/new/service", "/new/legal", "/new/other", "/new/odo"):
        assert client.get(f"/v/{v['id']}{path}").status_code == 200, path
    assert client.get(f"/v/{v['id']}/new/fuel?fuel=diesel").status_code == 404
    assert all(client.get(f"/v/{v['id']}/tasks/{t['id']}").status_code == 200 for t in tasks.listing(conn, v))


def test_security(client):
    assert client.post("/vehicles/new", data={"name": "x"}).status_code == 400
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 400
    fresh = client.application.test_client()
    assert fresh.get("/").location == "/who" and fresh.get("/who").status_code == 200
    make(client, name="<script>x</script>")
    assert "<script>x" not in client.get("/", follow_redirects=True).text


LICENCE = {"plate": "ΑΒΓ-1234", "first_reg": "2019-05-06", "make": "TEST", "model": "Μ1", "vin": "1", "kind": "car",
           "cc": 1200, "kw": 60, "co2": 9999, "fuels": ["petrol", "lpg", "κακό"], "unsure": ["plate"], "owner": "ΟΝΟΜΑ"}


def test_licence_parse_and_scan_page(client, monkeypatch):
    got = scan.parse("ορίστε\n" + json.dumps(LICENCE))
    assert got["values"]["fuel2"] == "lpg" and "owner" not in got["values"] and "co2" not in got["values"]
    assert {"plate", "vin", "co2"} <= set(got["check"])
    for bad in ("τίποτα", "{}", "[1]"):
        with pytest.raises(scan.ScanError):
            scan.parse(bad)
    with pytest.raises(scan.ScanError):
        scan.shrink(b"not an image")
    monkeypatch.setattr(scan, "call_claude", lambda *a: json.dumps(LICENCE))
    monkeypatch.setattr(scan, "shrink", lambda raw: raw)
    with client.session_transaction() as s:
        token = s["csrf"]
    import io
    r = client.post("/vehicles/scan", data={"csrf_token": token, "photo": (io.BytesIO(b"x"), "a.jpg")})
    assert r.status_code == 200 and "ΑΒΓ-1234" in r.text and re.search(r"έλεγξέ το", r.text)
    assert db.connect(client.data).execute("SELECT COUNT(*) FROM vehicles").fetchone()[0] == 0


def test_backup(client, tmp_path):
    make(client)
    out = backup.run(client.data, tmp_path / "b", mount=None)
    assert db.sqlite3.connect(out).execute("SELECT COUNT(*) FROM vehicles").fetchone()[0] == 1
    assert backup.age_days(client.data) == 0
    with pytest.raises(RuntimeError):
        backup.run(client.data, tmp_path / "b", mount=str(tmp_path / "missing"))


def snap(c, vid, monkeypatch, **reply):
    import io
    from PIL import Image
    monkeypatch.setattr(scan, "call_claude", lambda *a: json.dumps(reply))
    raw = io.BytesIO()
    Image.new("RGB", (60, 40), "red").save(raw, "JPEG")
    raw.seek(0)
    with c.session_transaction() as s:
        token = s["csrf"]
    return c.post(f"/v/{vid}/photo", data={"csrf_token": token, "photo": (raw, "a.jpg")})


def test_photo_prefills_then_attaches(client, monkeypatch, tmp_path):
    conn, v = make(client)
    r = snap(client, v["id"], monkeypatch, type="fuel", date="2026-12-01", km=10500, qty=32.105, price=1.799, cost=57.76,
             fuel="diesel", product="Αμόλυβδη 98", unsure=["km"])
    assert r.status_code == 200 and 'value="32,105"' in r.text and f"/v/{v['id']}/new/fuel" in r.text
    assert conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0] == 0
    name = re.search(r'name="photos" value="([0-9a-f]{32}\.jpg)"', r.text).group(1)
    assert client.get(f"/photos/{name}").status_code == 200 and client.get("/photos/../garage.db").status_code == 404
    assert fill(client, v["id"], 1, 10500, "32,105", photos=name).status_code == 302
    eid = conn.execute("SELECT entry_id FROM entry_photos WHERE name=?", (name,)).fetchone()[0]
    fill(client, v["id"], 0, 10900, "20", photos=name)
    assert conn.execute("SELECT COUNT(*) FROM entry_photos").fetchone()[0] == 1
    backup.run(client.data, tmp_path / "b", mount=None)
    assert (tmp_path / "b/photos" / name).exists()
    post(client, f"/v/{v['id']}/entry/{eid}/delete", sure="on")
    assert not (client.data / "photos" / name).exists()


def test_photo_parse_rejects_nonsense(client, monkeypatch):
    conn, v = make(client)
    got = photos.parse(json.dumps({"type": "service", "km": -5, "cost": "x", "date": "2999-01-01", "items": ["oil", "chain", "kteo"],
                                   "extra": ["Λάμπα, εμπρός"]}), v)
    assert got["picked"] == ["oil"] and "km" not in got["v"] and "cost" not in got["v"] and "date" not in got["v"]
    assert "ΚΤΕΟ" in got["extra"] and "Λάμπα  εμπρός" in got["extra"]
    assert snap(client, v["id"], monkeypatch, type="cat").status_code == 400
    assert not list((client.data / "photos").glob("*"))


def test_pdf_pages_become_images(client, monkeypatch):
    import io
    from PIL import Image
    pages, raw = [Image.new("RGB", (300, 420), c) for c in ("white", "red", "blue", "green", "black")], io.BytesIO()
    pages[0].save(raw, "PDF", save_all=True, append_images=pages[1:])
    images, more = scan.load([raw.getvalue()], 4)
    assert len(images) == 4 and more and all(i[:2] == b"\xff\xd8" for i in images)
    with pytest.raises(scan.ScanError):
        scan.load([b"%PDF-1.4 broken"], 4)
    conn, v = make(client)
    monkeypatch.setattr(scan, "call_claude", lambda *a: json.dumps({"type": "legal", "cost": 210.5, "items": ["insurance"], "expires": "2099-05-06"}))
    with client.session_transaction() as s:
        token = s["csrf"]
    r = client.post(f"/v/{v['id']}/photo", data={"csrf_token": token, "photo": (io.BytesIO(raw.getvalue()), "a.pdf")})
    assert r.status_code == 200 and "210,50" in r.text and "πρώτες 4" in r.text and r.text.count('name="photos"') == 4
    assert 'name="expires" value="2099-05-06"' in r.text
    r = post(client, f"/v/{v['id']}/new/legal", item="insurance", cost="210,50", expires="2099-05-06")
    assert 'value="2099-05-06"' in client.get(r.location).text


def test_new_paper_replaces_reminder(client):
    conn, v = make(client)
    today, due = date.today(), date.today() + timedelta(days=14)
    row = lambda: conn.execute("SELECT * FROM tasks WHERE code='kteo'").fetchone()
    conn.execute("UPDATE tasks SET next_date=?, confirmed=1 WHERE code='kteo'", (due.isoformat(),))
    conn.commit()
    r = post(client, f"/v/{v['id']}/new/legal", item="kteo", date=today.isoformat(), cost="50")
    later = fmt.add_months(due, 24).isoformat()
    assert row()["next_date"] == later  # χωρίς να πατηθεί τίποτα στη δεύτερη σελίδα
    page = client.get(r.location).text
    assert "καταργήθηκε" in page and f'value="{later}"' in page
    assert conn.execute("SELECT COUNT(*) FROM tasks WHERE code='kteo'").fetchone()[0] == 1
    old = (today - timedelta(days=900)).isoformat()
    post(client, f"/v/{v['id']}/new/legal", item="kteo", date=old, cost="50")
    assert row()["next_date"] == later  # παλιό χαρτί δεν τη γυρίζει πίσω
    eid = row()["entry_id"]
    post(client, f"/v/{v['id']}/entry/{eid}/delete", sure="on")
    assert row()["next_date"] == due.isoformat()
    post(client, f"/v/{v['id']}/new/legal", item="kteo", date=today.isoformat(), cost="50", expires="2099-05-06")
    assert row()["next_date"] == "2099-05-06"


def test_old_database_gets_new_columns(tmp_path):
    import sqlite3
    old = sqlite3.connect(tmp_path / "garage.db")
    old.execute("CREATE TABLE tasks (id INTEGER PRIMARY KEY, vehicle_id INTEGER, code TEXT, label TEXT, every_km INTEGER, "
                "every_months INTEGER, next_km INTEGER, next_date TEXT, confirmed INTEGER)")
    old.close()
    db.init(tmp_path)
    db.init(tmp_path)
    assert {"entry_id", "prev_km", "prev_date"} <= {r["name"] for r in db.connect(tmp_path).execute("PRAGMA table_info(tasks)")}


class FakeApi:
    def __init__(self, broken=()):
        self.sent, self.broken = [], broken

    def send(self, chat_id, text):
        if chat_id in self.broken:
            raise telegram.TelegramError("x")
        self.sent.append((chat_id, text))

    def typing(self, chat_id):
        pass


def test_alerts_once_per_step(client):
    conn, v = make(client)
    conn.execute("DELETE FROM tasks")
    due = date(2027, 5, 24)
    conn.execute("INSERT INTO tasks (vehicle_id, code, label, next_date, confirmed) VALUES (?,'kteo','ΚΤΕΟ',?,1)", (v["id"], due.isoformat()))
    conn.commit()
    sent = []
    for back in range(40, -4, -1):
        alerts.run(conn, sent.append, due - timedelta(days=back))
    assert [re.search(r"ΚΤΕΟ: (.*)", s)[1] for s in sent] == [
        "σε 30 ημέρες, 24/05/2027", "σε 7 ημέρες, 24/05/2027", "αύριο, 24/05/2027", "έληξε στις 24/05/2027"]
    conn.execute("UPDATE tasks SET next_date=NULL, next_km=10900")
    assert alerts.run(conn, sent.append, due) == 1 and "σε 900 χλμ" in sent[-1] and alerts.run(conn, sent.append, due) == 0


def test_bot_alerts_and_chat(client, monkeypatch):
    conn, v = make(client)
    fill(client, v["id"], 1, 10500, "20")
    conn.execute("UPDATE tasks SET next_date=? WHERE code='kteo'", (date.today().isoformat(),))
    conn.commit()
    state, morning = {}, datetime.combine(date.today(), datetime.min.time()).replace(hour=9)
    with pytest.raises(telegram.TelegramError):
        bot.morning(conn, client.data, FakeApi((1, 2)), [1, 2], state, morning)
    api = FakeApi((1,))
    bot.morning(conn, client.data, api, [1, 2], state, morning.replace(hour=8))
    assert not api.sent and not state
    bot.morning(conn, client.data, api, [1, 2], state, morning)
    bot.morning(conn, client.data, api, [1, 2], state, morning)
    assert len(api.sent) == 1 and "λήγει σήμερα" in api.sent[0][1]
    prompts = []
    monkeypatch.setattr(scan, "call_claude", lambda images, prompt, data, model: prompts.append(prompt) or "**36,00 €** <σύνολο>")
    say = lambda chat, text: bot.handle(conn, client.data, api, [2], {"message": {"chat": {"id": chat}, "text": text}})
    say(99, "πόσα;")
    assert not prompts and len(api.sent) == 1
    say(2, "πόσα έδωσα;")
    say(2, "και πέρσι;")
    assert "36,00 €" in prompts[0] and "πόσα έδωσα;" in prompts[1] and "Απάντησες" in prompts[1]
    say(2, "/new")
    say(2, "ξανά")
    assert "Απάντησες" not in prompts[-1]
    assert telegram.to_html("# Τίτλος\n- **α** <b>") == "<b>Τίτλος</b>\n• <b>α</b> &lt;b&gt;"
    assert all(len(p) <= telegram.LIMIT for p in telegram.split("α" * 9000))


def test_setup_env_keeps_other_keys(tmp_path):
    (tmp_path / ".env").write_text("A=1\nTELEGRAM_CHAT_IDS=5\n")
    bot.write_env(tmp_path, {"TELEGRAM_CHAT_IDS": "5 6"})
    assert (tmp_path / ".env").read_text() == "A=1\nTELEGRAM_CHAT_IDS=5 6\n"
    assert (tmp_path / ".env").stat().st_mode & 0o777 == 0o600


def encode(points):
    out, last = "", (0, 0)
    for p in points:
        now = tuple(round(x * 1e6) for x in p)
        for d in (now[0] - last[0], now[1] - last[1]):
            d = ~(d << 1) if d < 0 else d << 1
            while d >= 32:
                out, d = out + chr((32 | d & 31) + 63), d >> 5
            out += chr(d + 63)
        last = now
    return out


def fake_net(monkeypatch, asked):
    main, ramp = trip.STATIONS[0], next(s for s in trip.STATIONS if s["side"])
    assert not main["side"]
    (a, b), (c, d) = main["points"][0], ramp["points"][0]
    road = [(a - .01, b), (a + .01, b), (c - .01, d + .0002), (c + .01, d + .0002)]  # περνά ~17 μ. δίπλα από τον πλευρικό
    make_trip = lambda line, km, sec, toll: {"legs": [{"shape": encode(line)}], "summary": {"length": km, "time": sec, "has_toll": toll, "has_ferry": False}}

    def fetch(url, body=None, timeout=0):
        asked.append((url, body))
        if "photon" in url:
            return json.dumps({"features": [{"properties": {"name": "Πόλη", "country": "Ελλάς"}, "geometry": {"coordinates": [23.7, 38.0]}}]}).encode()
        if body:
            free = "costing_options" in body
            return json.dumps({"trip": make_trip(road, 120 if free else 100, 9000 if free else 3700, not free)}).encode()
        raise OSError("χωρίς δίκτυο")
    monkeypatch.setattr(trip, "fetch", fetch)
    return main


def test_trip_costs(client, monkeypatch):
    conn, v = make(client)
    asked = []
    main = fake_net(monkeypatch, asked)
    assert client.get(f"/v/{v['id']}/trip").status_code == 200
    fill(client, v["id"], 20, 10000, "40")
    fill(client, v["id"], 3, 10500, "30", price="2,000")
    url = f"/v/{v['id']}/trip"
    r = client.get(url, query_string={"from": "Α", "to": "Β", "to_ll": "39.10000,22.50000", "people": "2", "use": "6,0", "both": "on"})
    toll = main["prices"][max(y for y in main["prices"] if int(y) <= date.today().year)][1]
    assert r.status_code == 200 and "Πιο γρήγορη" in r.text and "χωρίς διόδια" in r.text
    assert fmt.eur(2400 + 2 * toll) in r.text and fmt.eur(1200 + toll) in r.text and fmt.eur(2880) in r.text
    assert r.text.count('class="tolls"') == 1 and "2 ώ. 4 λ." in r.text
    assert "tile.openstreetmap.org" in r.headers["Content-Security-Policy"] and "openstreetmap" not in client.get("/").headers["Content-Security-Policy"]
    sent = json.dumps([b for _, b in asked if b])
    assert "39.1" in sent and "Δοκιμή" not in str(asked)
    assert 'value="Πόλη"' in client.get(url).text  # θυμάται την αφετηρία
    assert client.get(url, query_string={"from": "Α", "to": ""}).status_code == 400
    assert client.get("/trip/places?q=Ξψω").json[0]["ll"] == "38.00000,23.70000"
    assert client.get("/trip/places?q=ΘΕΣΣΑΛΟΝΙΚ").json[0]["name"] == "Θεσσαλονίκη"
    monkeypatch.setattr(trip, "fetch", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    r = client.get(url, query_string={"from": "Α", "from_ll": "38.1,23.1", "to": "Β", "to_ll": "39.1,22.5"})
    assert r.status_code == 400 and "δεν απαντά" in r.text


def test_toll_table():
    names = [s["name"] for s in trip.STATIONS]
    assert len(names) == len(set(names)) > 100
    for s in trip.STATIONS:
        assert s["points"] and all(34 < a < 42 and 19 < b < 30 for a, b in s["points"])
        assert all(0 < moto <= car < 2000 for moto, car in s["prices"].values())
    main = next(s for s in trip.STATIONS if "2027" in s["prices"] and not s["side"])
    (a, b), line = main["points"][0], [(main["points"][0][0] - .01, main["points"][0][1]), (main["points"][0][0] + .01, main["points"][0][1])]
    cost = lambda kind, year: next(t["cost"] for t in trip.tolls(line, kind, date(year, 1, 1)) if t["name"] == main["name"])
    assert cost("car", 2026) == main["prices"]["2026"][1] and cost("moto", 2027) == main["prices"]["2027"][0]
    assert cost("car", 2030) == main["prices"][max(main["prices"])][1]


def upload(c, url, files, **form):
    with c.session_transaction() as s:
        token = s["csrf"]
    return c.post(url, data=form | {"csrf_token": token, "photo": files}, content_type="multipart/form-data")


def picture(color="red", kind="JPEG"):
    import io
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (300, 200), color).save(out, kind)
    return io.BytesIO(out.getvalue()), "x." + kind.lower()


def test_add_documents_to_saved_entry(client, monkeypatch):
    monkeypatch.setattr(scan, "call_claude", lambda *a: pytest.fail("δεν χρειάζεται AI"))
    conn, v = make(client)
    fill(client, v["id"], 2, 10500, "20")
    eid = conn.execute("SELECT id FROM entries").fetchone()[0]
    url, names = f"/v/{v['id']}/entry/{eid}", lambda: [r[0] for r in conn.execute("SELECT name FROM entry_photos ORDER BY rowid")]
    form = {"date": date.today().isoformat(), "km": "10500", "qty": "20", "price": "1,8", "full": "on"}
    assert upload(client, url, [picture()], **form).status_code == 302 and len(names()) == 1
    first = names()[0]
    assert upload(client, url, [picture("blue"), picture("white", "PDF")], photos=first, **form).status_code == 302
    assert len(names()) == 3 and names()[0] == first
    r = upload(client, url, [picture()], photos=names(), **(form | {"qty": "", "price": ""}))  # λάθος στη φόρμα: το αρχείο δεν χάνεται
    assert r.status_code == 400 and r.text.count('name="photos"') == 4 and len(names()) == 3
    assert upload(client, url, [(__import__("io").BytesIO(b"zzz"), "a.jpg")], photos=names(), **form).status_code == 400
    upload(client, url, [picture() for _ in range(14)], photos=names(), **form)
    assert len(names()) == photos.KEEP
    r = upload(client, f"/v/{v['id']}/new/service", [picture()], item="oil", cost="50", date=date.today().isoformat())
    assert r.status_code == 302 and len(names()) == photos.KEEP + 1


def test_vehicle_gallery(client):
    import os
    conn, v = make(client)
    url, names = f"/v/{v['id']}/gallery", lambda: [r[0] for r in conn.execute("SELECT name FROM vehicle_photos ORDER BY rowid")]
    assert upload(client, url, [picture(), picture("blue")]).status_code == 302
    a, b = names()
    assert a in client.get(f"/v/{v['id']}").text and "immutable" in client.get(f"/photos/{a}").headers["Cache-Control"]
    for n in (a, b):
        os.utime(client.data / "photos" / n, (0, 0))
    fill(client, v["id"], 1, 10500, "20", photos=a)  # φωτογραφία οχήματος δεν γίνεται φωτογραφία καταχώρισης
    assert conn.execute("SELECT COUNT(*) FROM entry_photos").fetchone()[0] == 0
    assert upload(client, url, [picture("green")]).status_code == 302  # η εκκαθάριση παλιών δεν τις αγγίζει
    c = names()[2]
    assert all((client.data / "photos" / n).exists() for n in (a, b, c))
    post(client, url, photos=[b, c], cover=c)
    assert names() == [b, c] and not (client.data / "photos" / a).exists() and c in client.get(f"/v/{v['id']}").text
    assert upload(client, url, [(__import__("io").BytesIO(b"%PDF"), "a.pdf")]).status_code == 400


def test_name_for_map_point(client, monkeypatch):
    make(client)
    seen = []
    answer = {"features": [{"properties": {"street": "Οδός", "housenumber": "5", "city": "Πόλη"}, "geometry": {"coordinates": [1, 2]}}]}
    monkeypatch.setattr(trip, "fetch", lambda url, **k: seen.append(url) or json.dumps(answer).encode())
    assert client.get("/trip/here?lat=38.123456&lon=23.5").json["name"] == "Οδός 5, Πόλη" and "lat=38.12346&lon=23.50000" in seen[0]
    for bad in ("lat=nan&lon=1", "lat=99&lon=1", "lat=x&lon=1", ""):
        assert client.get("/trip/here?" + bad).status_code == 400
    monkeypatch.setattr(trip, "fetch", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    assert client.get("/trip/here?lat=38&lon=23").json["name"] == "Σημείο στον χάρτη"
