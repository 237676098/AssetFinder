import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import sqlite_vec

SCHEMA = """
CREATE TABLE IF NOT EXISTS workspaces (
    id TEXT PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    exclude_globs TEXT NOT NULL DEFAULT '[]',
    created_at REAL NOT NULL,
    last_scan_at REAL
);

CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    primary_path TEXT NOT NULL,
    related_paths TEXT NOT NULL,
    display_name TEXT NOT NULL,
    status TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    caption TEXT NOT NULL,
    thumbnail_key TEXT,
    preview_key TEXT,
    width INTEGER,
    height INTEGER,
    size_bytes INTEGER,
    mtime REAL,
    meta TEXT NOT NULL DEFAULT '{}',
    embedding_version TEXT,
    vlm_version TEXT,
    vlm_confidence REAL,
    indexed_at REAL NOT NULL,
    error TEXT,
    FOREIGN KEY(workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS asset_files (
    asset_id TEXT NOT NULL,
    path TEXT NOT NULL,
    size INTEGER NOT NULL,
    mtime REAL NOT NULL,
    hash TEXT,
    PRIMARY KEY(asset_id, path),
    FOREIGN KEY(asset_id) REFERENCES assets(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_assets_workspace ON assets(workspace_id);
CREATE INDEX IF NOT EXISTS idx_assets_kind ON assets(kind);
CREATE INDEX IF NOT EXISTS idx_assets_status ON assets(status);

CREATE VIRTUAL TABLE IF NOT EXISTS asset_vectors USING vec0(
    asset_id TEXT PRIMARY KEY,
    workspace_id TEXT PARTITION KEY,
    kind TEXT,
    status TEXT,
    embedding FLOAT[512] DISTANCE_METRIC=cosine
);

CREATE VIRTUAL TABLE IF NOT EXISTS caption_vectors USING vec0(
    asset_id TEXT PRIMARY KEY,
    workspace_id TEXT PARTITION KEY,
    kind TEXT,
    status TEXT,
    embedding FLOAT[512] DISTANCE_METRIC=cosine
);
"""


def _load_vector_extension(conn: sqlite3.Connection) -> None:
    if not hasattr(conn, "enable_load_extension"):
        raise RuntimeError("当前 Python 不支持 SQLite 扩展加载，无法使用 sqlite-vec")
    conn.enable_load_extension(True)
    try:
        sqlite_vec.load(conn)
    finally:
        conn.enable_load_extension(False)


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            columns = {row["name"] for row in conn.execute("pragma table_info(assets)")}
            if "vlm_version" not in columns:
                conn.execute("alter table assets add column vlm_version TEXT")
            if "vlm_confidence" not in columns:
                conn.execute("alter table assets add column vlm_confidence REAL")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        try:
            _load_vector_extension(conn)
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()