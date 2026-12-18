"""
Dual-mode DB client: SQLite (local dev) or PostgreSQL (Supabase).
Switches automatically based on DATABASE_URL env var.
"""
import sqlite3
import hashlib
import json
import os
from contextlib import closing, contextmanager
import config

_USE_PG = bool(config.DATABASE_URL)

if _USE_PG:
    import psycopg2
    import psycopg2.extras

_DB_PATH = "./fraud_cache.db"
_pg_conn = None


def _pg():
    global _pg_conn
    if _pg_conn is None or _pg_conn.closed:
        _pg_conn = psycopg2.connect(config.DATABASE_URL)
    return _pg_conn


def _sqlite():
    conn = sqlite3.connect(_DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    biotag TEXT PRIMARY KEY,
    first_name TEXT,
    last_name TEXT,
    salary REAL,
    iban TEXT,
    residence_city TEXT,
    residence_lat REAL,
    residence_lng REAL,
    phishing_prob REAL DEFAULT 0.5,
    description TEXT
);

CREATE TABLE IF NOT EXISTS transactions (
    id TEXT PRIMARY KEY,
    sender_id TEXT,
    recipient_id TEXT,
    txn_type TEXT,
    amount REAL,
    location TEXT,
    location_city TEXT,
    payment_method TEXT,
    sender_iban TEXT,
    recipient_iban TEXT,
    balance_after REAL,
    description TEXT,
    ts TEXT
);

CREATE TABLE IF NOT EXISTS gps_traces (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    biotag TEXT,
    ts TEXT,
    lat REAL,
    lng REAL,
    city TEXT
);

CREATE TABLE IF NOT EXISTS sms_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_biotag TEXT,
    from_field TEXT,
    to_field TEXT,
    msg_date TEXT,
    content TEXT
);

CREATE TABLE IF NOT EXISTS mail_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_biotag TEXT,
    from_field TEXT,
    to_field TEXT,
    subject TEXT,
    msg_date TEXT,
    body TEXT
);

CREATE TABLE IF NOT EXISTS audio_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filename TEXT UNIQUE,
    user_biotag TEXT,
    call_ts TEXT,
    file_path TEXT,
    transcript TEXT
);

CREATE TABLE IF NOT EXISTS risk_scores (
    transaction_id TEXT PRIMARY KEY,
    user_biotag TEXT,
    behavior_score REAL DEFAULT 0,
    geo_score REAL DEFAULT 0,
    comms_score REAL DEFAULT 0,
    audio_score REAL DEFAULT 0,
    fusion_score REAL DEFAULT 0,
    is_fraud INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS llm_cache (
    content_hash TEXT PRIMARY KEY,
    model TEXT,
    response TEXT,
    created_at TEXT DEFAULT (datetime('now'))
);
"""

PG_SCHEMA = SCHEMA.replace(
    "INTEGER PRIMARY KEY AUTOINCREMENT",
    "SERIAL PRIMARY KEY"
).replace("datetime('now')", "NOW()")


def init():
    if _USE_PG:
        conn = _pg()
        with conn.cursor() as cur:
            cur.execute(PG_SCHEMA)
        conn.commit()
    else:
        with closing(_sqlite()) as conn:
            conn.executescript(SCHEMA)


@contextmanager
def cursor():
    if _USE_PG:
        conn = _pg()
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            yield cur
        conn.commit()
    else:
        conn = _sqlite()
        try:
            yield conn.cursor()
            conn.commit()
        finally:
            conn.close()


def execute(sql, params=()):
    if _USE_PG:
        sql = sql.replace("?", "%s").replace(
            "OR IGNORE", "ON CONFLICT DO NOTHING"
        ).replace("OR REPLACE", "ON CONFLICT DO NOTHING")
        conn = _pg()
        with conn.cursor() as cur:
            cur.execute(sql, params)
        conn.commit()
    else:
        conn = _sqlite()
        conn.execute(sql, params)
        conn.commit()
        conn.close()


def executemany(sql, rows):
    if _USE_PG:
        sql = sql.replace("?", "%s").replace(
            "OR IGNORE", "ON CONFLICT DO NOTHING"
        ).replace("OR REPLACE", "ON CONFLICT DO NOTHING")
        conn = _pg()
        with conn.cursor() as cur:
            psycopg2.extras.execute_batch(cur, sql, rows)
        conn.commit()
    else:
        conn = _sqlite()
        conn.executemany(sql, rows)
        conn.commit()
        conn.close()


def fetchall(sql, params=()):
    if _USE_PG:
        sql = sql.replace("?", "%s")
        conn = _pg()
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]
    else:
        conn = _sqlite()
        rows = conn.execute(sql, params).fetchall()
        conn.close()
        return [dict(r) for r in rows]


def fetchone(sql, params=()):
    rows = fetchall(sql, params)
    return rows[0] if rows else None


def cache_get(content: str) -> str | None:
    h = hashlib.sha256(content.encode()).hexdigest()
    row = fetchone("SELECT response FROM llm_cache WHERE content_hash=?", (h,))
    return row["response"] if row else None


def cache_set(content: str, model: str, response: str):
    h = hashlib.sha256(content.encode()).hexdigest()
    try:
        execute(
            "INSERT OR IGNORE INTO llm_cache(content_hash,model,response) VALUES(?,?,?)",
            (h, model, response)
        )
    except Exception:
        pass
