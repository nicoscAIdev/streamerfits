"""Esquema SQLite. Todas las fechas se guardan en UTC, ISO 8601 con segundos."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from .config import StreamerConfig

SCHEMA = """
CREATE TABLE IF NOT EXISTS countries (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS streamers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    country_code TEXT NOT NULL REFERENCES countries(code),
    UNIQUE (name, country_code)
);
CREATE TABLE IF NOT EXISTS channels (
    id INTEGER PRIMARY KEY,
    streamer_id INTEGER NOT NULL REFERENCES streamers(id),
    platform TEXT NOT NULL,
    slug TEXT NOT NULL,
    external_id TEXT,
    UNIQUE (platform, slug)
);
CREATE TABLE IF NOT EXISTS streams (
    id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL REFERENCES channels(id),
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    category TEXT,
    started_at TEXT,
    detected_at TEXT NOT NULL,
    ended_at TEXT,
    UNIQUE (channel_id, external_id)
);
-- Una fila por descarga. Las duplicadas no tienen archivo, pero se registran
-- para medir cada cuánto cambia realmente la miniatura.
CREATE TABLE IF NOT EXISTS captures (
    id INTEGER PRIMARY KEY,
    stream_id INTEGER NOT NULL REFERENCES streams(id),
    captured_at TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    dhash TEXT NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    duplicate_of INTEGER REFERENCES captures(id),
    path TEXT,
    deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS captures_by_stream ON captures (stream_id, captured_at);
-- Estimaciones de un modelo: nunca son datos confirmados.
CREATE TABLE IF NOT EXISTS analyses (
    id INTEGER PRIMARY KEY,
    capture_id INTEGER NOT NULL REFERENCES captures(id),
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    analyzed_at TEXT NOT NULL,
    duration_seconds REAL NOT NULL,
    result_json TEXT,
    error TEXT,
    CHECK ((result_json IS NULL) <> (error IS NULL))
);
CREATE INDEX IF NOT EXISTS analyses_by_capture ON analyses (capture_id);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")  # permite `analyze` junto al monitor
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def to_db(moment: datetime | None) -> str | None:
    return moment.astimezone(UTC).isoformat(timespec="seconds") if moment else None


def ensure_channel(conn: sqlite3.Connection, s: StreamerConfig) -> int:
    with conn:
        conn.execute("INSERT OR IGNORE INTO countries VALUES (?, ?)", (s.country_code, s.country_name))
        conn.execute("INSERT OR IGNORE INTO streamers (name, country_code) VALUES (?, ?)", (s.name, s.country_code))
        conn.execute(
            """INSERT OR IGNORE INTO channels (streamer_id, platform, slug)
               SELECT id, ?, ? FROM streamers WHERE name = ? AND country_code = ?""",
            (s.platform, s.slug, s.name, s.country_code),
        )
    row = conn.execute("SELECT id FROM channels WHERE platform = ? AND slug = ?", (s.platform, s.slug)).fetchone()
    return row["id"]
