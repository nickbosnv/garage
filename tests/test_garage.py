import json
import re
from datetime import date, timedelta

import pytest

from garage import backup, db, fmt, photos, scan, stats, tasks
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
