"""SQLite: οχήματα, καταχωρίσεις, εργασίες ανά καταχώριση, υπενθυμίσεις."""
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS vehicles (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('car','moto')),
  plate TEXT, make TEXT, model TEXT, first_reg TEXT, cc INTEGER, kw INTEGER, co2 INTEGER, vin TEXT,
  fuel1 TEXT NOT NULL, fuel2 TEXT, start_km INTEGER NOT NULL DEFAULT 0, archived INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')));
CREATE TABLE IF NOT EXISTS entries (
  id INTEGER PRIMARY KEY, vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
  grp TEXT NOT NULL CHECK (grp IN ('fuel','service','legal','other','odo')),
  date TEXT NOT NULL, km INTEGER, cost INTEGER NOT NULL DEFAULT 0, place TEXT, note TEXT, who TEXT,
  fuel TEXT, product TEXT, qty INTEGER, price INTEGER, full INTEGER NOT NULL DEFAULT 0,
  missed INTEGER NOT NULL DEFAULT 0, pct_from INTEGER, pct_to INTEGER,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')));
CREATE INDEX IF NOT EXISTS entries_vehicle ON entries(vehicle_id, date);
CREATE TABLE IF NOT EXISTS entry_items (
  entry_id INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE, code TEXT, label TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS entry_photos (
  entry_id INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS vehicle_photos (
  vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE, name TEXT NOT NULL UNIQUE,
  cover INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY, vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
  code TEXT, label TEXT NOT NULL, every_km INTEGER, every_months INTEGER, next_km INTEGER, next_date TEXT,
  confirmed INTEGER NOT NULL DEFAULT 0, entry_id INTEGER, prev_km INTEGER, prev_date TEXT, UNIQUE (vehicle_id, label));
CREATE TABLE IF NOT EXISTS alerts (
  task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE, due TEXT NOT NULL, step INTEGER NOT NULL,
  PRIMARY KEY (task_id, due, step));
CREATE TABLE IF NOT EXISTS chat (
  id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL, asked_at TEXT NOT NULL, question TEXT NOT NULL, answer TEXT NOT NULL);
"""


def connect(data: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(data / "garage.db", timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init(data: Path) -> None:
    data.mkdir(parents=True, exist_ok=True)
    conn = connect(data)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    have = {r["name"] for r in conn.execute("PRAGMA table_info(tasks)")}
    for name, kind in (("entry_id", "INTEGER"), ("prev_km", "INTEGER"), ("prev_date", "TEXT")):  # βάσεις πριν τις 29/12/2026
        if name not in have:
            conn.execute(f"ALTER TABLE tasks ADD COLUMN {name} {kind}")
    conn.commit()
    conn.close()
    (data / "garage.db").chmod(0o600)


def insert(conn, table: str, values: dict) -> int:
    """Τα ονόματα πίνακα/στηλών έρχονται πάντα από τον κώδικα, ποτέ από τον χρήστη."""
    cols = ", ".join(values)
    return conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({', '.join('?' * len(values))})",
                        list(values.values())).lastrowid


def update(conn, table: str, row_id: int, values: dict) -> None:
    conn.execute(f"UPDATE {table} SET {', '.join(k + '=?' for k in values)} WHERE id=?", [*values.values(), row_id])
