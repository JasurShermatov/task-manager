"""SQLite (WAL). Har bir oqim (thread) uchun alohida ulanish."""
import json
import sqlite3
import threading
from datetime import datetime, timezone

from . import config

_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, login TEXT NOT NULL UNIQUE, pass_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('admin','boss','head')), department TEXT DEFAULT '',
  position TEXT DEFAULT '', active INTEGER DEFAULT 1, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS files(
  id INTEGER PRIMARY KEY, owner_id INTEGER, name TEXT, mime TEXT, path TEXT, size INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, description TEXT DEFAULT '',
  creator_id INTEGER NOT NULL, assignee_id INTEGER NOT NULL,
  created_at TEXT NOT NULL, deadline_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',  -- open | overdue | done | late | incomplete | cancelled
  answered_at TEXT, answer_text TEXT, ai_complete INTEGER, ai_comment TEXT,
  boss_comment TEXT, file_ids TEXT DEFAULT '[]', notified TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_tasks_assignee ON tasks(assignee_id, status);
CREATE TABLE IF NOT EXISTS task_answers(
  id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL, user_id INTEGER NOT NULL, text TEXT,
  file_ids TEXT DEFAULT '[]', ai_complete INTEGER, ai_comment TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS task_events(
  id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL, user_id INTEGER, event TEXT NOT NULL,
  detail TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS seen(
  user_id INTEGER NOT NULL, key TEXT NOT NULL, last_id INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(user_id, key));
CREATE TABLE IF NOT EXISTS task_notes(
  id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL, user_id INTEGER NOT NULL, role TEXT NOT NULL,
  text TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_task_notes ON task_notes(task_id, id);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL,
  meta TEXT DEFAULT '{}', archived INTEGER DEFAULT 0, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_messages_user ON messages(user_id, id);
CREATE TABLE IF NOT EXISTS facts(
  id INTEGER PRIMARY KEY, scope TEXT NOT NULL,  -- company | department | user
  department TEXT DEFAULT '', user_id INTEGER, text TEXT NOT NULL, created_by INTEGER, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sources(
  id INTEGER PRIMARY KEY, department TEXT NOT NULL, owner_id INTEGER, kind TEXT NOT NULL,  -- gsheet | api | file
  name TEXT NOT NULL, config TEXT DEFAULT '{}', status TEXT DEFAULT 'new', error TEXT DEFAULT '',
  tables TEXT DEFAULT '[]', rows INTEGER DEFAULT 0, last_sync TEXT, created_at TEXT NOT NULL);
-- Xotira: hamma narsa (hujjat bo'laklari, suhbat, vazifa, fakt) bitta indeksda
CREATE TABLE IF NOT EXISTS chunks(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL,   -- doc | msg | task | fact
  ref TEXT DEFAULT '', department TEXT DEFAULT '', user_id INTEGER,  -- user_id: shaxsiy bo'lsa egasi
  title TEXT DEFAULT '', text TEXT NOT NULL, created_at TEXT NOT NULL,
  emb BLOB, emb_model TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_chunks_ref ON chunks(kind, ref);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, title);
CREATE TABLE IF NOT EXISTS group_members(user_id INTEGER PRIMARY KEY, added_at TEXT);
CREATE TABLE IF NOT EXISTS group_messages(
  id INTEGER PRIMARY KEY, user_id INTEGER, content TEXT NOT NULL, meta TEXT DEFAULT '{}', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS groups(id INTEGER PRIMARY KEY, name TEXT NOT NULL, created_by INTEGER, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS group_users(group_id INTEGER NOT NULL, user_id INTEGER NOT NULL, added_at TEXT, PRIMARY KEY(group_id, user_id));
CREATE TABLE IF NOT EXISTS group_msgs(
  id INTEGER PRIMARY KEY, group_id INTEGER NOT NULL, user_id INTEGER, content TEXT NOT NULL, meta TEXT DEFAULT '{}', created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_group_msgs ON group_msgs(group_id, id);
CREATE TABLE IF NOT EXISTS departments(name TEXT PRIMARY KEY, created_at TEXT);
CREATE TABLE IF NOT EXISTS usage(
  id INTEGER PRIMARY KEY, user_id INTEGER, day TEXT, model TEXT, input_tokens INTEGER, output_tokens INTEGER, calls INTEGER DEFAULT 1);
"""


def conn() -> sqlite3.Connection:
    c = getattr(_local, "c", None)
    if c is None:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(config.DB_PATH, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA busy_timeout=30000")
        c.execute("PRAGMA foreign_keys=ON")
        _local.c = c
    return c


def q(sql, args=()):
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def one(sql, args=()):
    r = conn().execute(sql, args).fetchone()
    return dict(r) if r else None


def run(sql, args=()):
    cur = conn().execute(sql, args)
    return cur.lastrowid


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def init():
    c = conn()
    c.executescript(SCHEMA)
    for k, v in config.DEFAULT_SETTINGS.items():
        c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
    if not c.execute("SELECT 1 FROM settings WHERE key='departments_seeded'").fetchone():
        for d in config.DEFAULT_DEPARTMENTS:
            c.execute("INSERT OR IGNORE INTO departments(name,created_at) VALUES(?,?)", (d, now()))
        c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('departments_seeded','1')")


def setting(key: str, default: str = "") -> str:
    r = one("SELECT value FROM settings WHERE key=?", (key,))
    if key in config.SECRET_KEYS:
        v = (r["value"] or "") if r is not None else (config.DEFAULT_SETTINGS.get(key, default) or default)
        v = "".join(ch for ch in v if 33 <= ord(ch) < 127)
        return v if v.startswith("sk-") else ""     # API kalit emas (boshqa matn qo'yilgan) — kiritilmagan hisoblanadi
    if r is None or r["value"] is None or r["value"] == "":
        return config.DEFAULT_SETTINGS.get(key, default) or default
    return r["value"]


def set_setting(key: str, value: str):
    run("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def jload(s, default=None):
    try:
        return json.loads(s) if s else default
    except Exception:
        return default


# ---------- o'qilgan/o'qilmagan (bildirishnoma belgilari) ----------
def seen_get(user_id: int, key: str):
    """-> oxirgi o'qilgan id; hali yozuv bo'lmasa None."""
    r = one("SELECT last_id FROM seen WHERE user_id=? AND key=?", (user_id, key))
    return r["last_id"] if r else None


def seen_set(user_id: int, key: str, last_id: int):
    run("INSERT INTO seen(user_id,key,last_id) VALUES(?,?,?) ON CONFLICT(user_id,key) DO UPDATE SET last_id=MAX(last_id, excluded.last_id)",
        (user_id, key, int(last_id or 0)))
