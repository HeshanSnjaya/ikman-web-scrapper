"""SQLite storage for jobs, scraped ads and per-job progress (used for resuming)."""
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime

DB_PATH = os.environ.get("IKMAN_DB", os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "ikman.db"))

AD_COLUMNS = [
    "ad_id", "slug", "url", "title", "price", "price_value", "negotiable", "category", "location", "area",
    "brand", "model", "trim_edition", "year", "condition", "transmission", "body", "fuel", "engine", "mileage",
    "description", "seller_name", "phone_numbers", "phones_verified", "shop_name", "is_member", "is_verified",
    "membership", "posted_at", "properties", "image_urls",
]

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT,
    params TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    last_completed_page INTEGER NOT NULL DEFAULT 0,
    current_page INTEGER,
    total_pages INTEGER,
    total_listings INTEGER,
    message TEXT,
    created_at TEXT,
    updated_at TEXT,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS ads (
    {", ".join(c + (" TEXT PRIMARY KEY" if c == "ad_id" else "") for c in AD_COLUMNS)},
    first_scraped_at TEXT,
    last_scraped_at TEXT
);
CREATE TABLE IF NOT EXISTS job_ads (
    job_id INTEGER NOT NULL,
    ad_id TEXT NOT NULL,
    page INTEGER,
    status TEXT NOT NULL,
    note TEXT,
    processed_at TEXT,
    PRIMARY KEY (job_id, ad_id)
);
CREATE TABLE IF NOT EXISTS job_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL,
    ts TEXT,
    level TEXT,
    message TEXT
);
CREATE INDEX IF NOT EXISTS idx_job_ads_status ON job_ads(job_id, status);
CREATE INDEX IF NOT EXISTS idx_job_logs_job ON job_logs(job_id, id);
CREATE INDEX IF NOT EXISTS idx_ads_posted ON ads(posted_at);
"""

_lock = threading.RLock()


def now_str():
    return datetime.now().isoformat(timespec="seconds")


@contextmanager
def connect():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with _lock:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def init_db():
    with connect() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)


# ---------------------------------------------------------------- jobs
def create_job(name, params):
    with connect() as c:
        cur = c.execute(
            "INSERT INTO jobs(name, params, status, created_at, updated_at) VALUES (?,?,?,?,?)",
            (name, json.dumps(params), "pending", now_str(), now_str()))
        return cur.lastrowid


def update_job(job_id, **fields):
    fields["updated_at"] = now_str()
    cols = ", ".join(f"{k}=?" for k in fields)
    with connect() as c:
        c.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*fields.values(), job_id))


def _job_dict(row):
    d = dict(row)
    d["params"] = json.loads(d["params"])
    return d


def get_job(job_id):
    with connect() as c:
        row = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return _job_dict(row) if row else None


def list_jobs():
    with connect() as c:
        rows = c.execute("SELECT * FROM jobs ORDER BY id DESC").fetchall()
        counts = {}
        for r in c.execute("SELECT job_id, status, COUNT(*) n FROM job_ads GROUP BY job_id, status"):
            counts.setdefault(r["job_id"], {})[r["status"]] = r["n"]
    jobs = []
    for r in rows:
        d = _job_dict(r)
        d["counts"] = counts.get(d["id"], {})
        jobs.append(d)
    return jobs


def jobs_with_status(*statuses):
    with connect() as c:
        q = f"SELECT id FROM jobs WHERE status IN ({','.join('?' * len(statuses))})"
        return [r["id"] for r in c.execute(q, statuses)]


def delete_job(job_id):
    with connect() as c:
        c.execute("DELETE FROM job_ads WHERE job_id=?", (job_id,))
        c.execute("DELETE FROM job_logs WHERE job_id=?", (job_id,))
        c.execute("DELETE FROM jobs WHERE id=?", (job_id,))


def add_log(job_id, level, message):
    with connect() as c:
        c.execute("INSERT INTO job_logs(job_id, ts, level, message) VALUES (?,?,?,?)",
                  (job_id, now_str(), level, message))


def get_logs(job_id, after_id=0, limit=300):
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM (SELECT * FROM job_logs WHERE job_id=? AND id>? ORDER BY id DESC LIMIT ?) ORDER BY id",
            (job_id, after_id, limit)).fetchall()
        return [dict(r) for r in rows]


# ---------------------------------------------------------------- ads
def get_ad(ad_id):
    with connect() as c:
        row = c.execute("SELECT * FROM ads WHERE ad_id=?", (ad_id,)).fetchone()
        return dict(row) if row else None


def upsert_ad(rec):
    vals = [rec.get(c) for c in AD_COLUMNS]
    ts = now_str()
    updates = ", ".join(f"{c}=excluded.{c}" for c in AD_COLUMNS if c != "ad_id")
    with connect() as c:
        c.execute(
            f"INSERT INTO ads({', '.join(AD_COLUMNS)}, first_scraped_at, last_scraped_at) "
            f"VALUES ({', '.join('?' * (len(AD_COLUMNS) + 2))}) "
            f"ON CONFLICT(ad_id) DO UPDATE SET {updates}, last_scraped_at=excluded.last_scraped_at",
            (*vals, ts, ts))


def processed_ad_ids(job_id, statuses=("saved", "out_of_range", "gone")):
    with connect() as c:
        q = f"SELECT ad_id FROM job_ads WHERE job_id=? AND status IN ({','.join('?' * len(statuses))})"
        return {r["ad_id"] for r in c.execute(q, (job_id, *statuses))}


def mark_job_ad(job_id, ad_id, page, status, note=None):
    with connect() as c:
        c.execute(
            "INSERT INTO job_ads(job_id, ad_id, page, status, note, processed_at) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(job_id, ad_id) DO UPDATE SET page=excluded.page, status=excluded.status, "
            "note=excluded.note, processed_at=excluded.processed_at",
            (job_id, ad_id, page, status, note, now_str()))


def count_job_ads(job_id, status):
    with connect() as c:
        return c.execute("SELECT COUNT(*) FROM job_ads WHERE job_id=? AND status=?", (job_id, status)).fetchone()[0]


def _ads_filter(job_id, search):
    where, args, join = [], [], ""
    if job_id:
        join = "JOIN job_ads ja ON ja.ad_id = a.ad_id AND ja.job_id = ? AND ja.status = 'saved'"
        args.append(job_id)
    if search:
        like = f"%{search}%"
        where.append("(a.title LIKE ? OR a.brand LIKE ? OR a.model LIKE ? OR a.phone_numbers LIKE ? "
                     "OR a.location LIKE ? OR a.seller_name LIKE ? OR a.description LIKE ?)")
        args += [like] * 7
    return join, (" WHERE " + " AND ".join(where)) if where else "", args


def query_ads(job_id=None, search=None, limit=50, offset=0):
    join, where, args = _ads_filter(job_id, search)
    with connect() as c:
        total = c.execute(f"SELECT COUNT(*) FROM ads a {join}{where}", args).fetchone()[0]
        rows = c.execute(
            f"SELECT a.* FROM ads a {join}{where} ORDER BY a.posted_at DESC LIMIT ? OFFSET ?",
            (*args, limit, offset)).fetchall()
        return total, [dict(r) for r in rows]


def iter_ads(job_id=None, search=None):
    join, where, args = _ads_filter(job_id, search)
    with connect() as c:
        return [dict(r) for r in c.execute(
            f"SELECT a.* FROM ads a {join}{where} ORDER BY a.posted_at DESC", args)]
