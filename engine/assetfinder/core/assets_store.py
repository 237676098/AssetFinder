import json
from dataclasses import dataclass
from typing import Sequence

from .db import Database
from .models import FileStat


class AssetNotFound(KeyError):
    pass


@dataclass(frozen=True)
class AssetRecord:
    id: str
    workspace_id: str
    kind: str
    primary_path: str
    related_paths: tuple[str, ...]
    display_name: str
    status: str
    fingerprint: str
    caption: str
    thumbnail_key: str | None
    preview_key: str | None
    width: int | None
    height: int | None
    size_bytes: int | None
    mtime: float | None
    meta: dict
    embedding_version: str | None
    indexed_at: float
    error: str | None


@dataclass(frozen=True)
class AssetCard:
    id: str
    workspace_id: str
    kind: str
    display_name: str
    primary_path: str
    status: str
    thumbnail_key: str | None
    width: int | None
    height: int | None
    meta: dict
    caption: str
    score: float | None = None


def _row_to_record(row) -> AssetRecord:
    return AssetRecord(
        id=row["id"],
        workspace_id=row["workspace_id"],
        kind=row["kind"],
        primary_path=row["primary_path"],
        related_paths=tuple(json.loads(row["related_paths"])),
        display_name=row["display_name"],
        status=row["status"],
        fingerprint=row["fingerprint"],
        caption=row["caption"],
        thumbnail_key=row["thumbnail_key"],
        preview_key=row["preview_key"],
        width=row["width"],
        height=row["height"],
        size_bytes=row["size_bytes"],
        mtime=row["mtime"],
        meta=json.loads(row["meta"]),
        embedding_version=row["embedding_version"],
        indexed_at=row["indexed_at"],
        error=row["error"],
    )


def _record_to_card(record: AssetRecord) -> AssetCard:
    return AssetCard(
        id=record.id,
        workspace_id=record.workspace_id,
        kind=record.kind,
        display_name=record.display_name,
        primary_path=record.primary_path,
        status=record.status,
        thumbnail_key=record.thumbnail_key,
        width=record.width,
        height=record.height,
        meta=record.meta,
        caption=record.caption,
    )


def _row_to_card(row) -> AssetCard:
    return _record_to_card(_row_to_record(row))


def save_asset(db: Database, record: AssetRecord, files: Sequence[FileStat]) -> None:
    with db.connect() as conn:
        conn.execute(
            "insert into assets (id, workspace_id, kind, primary_path, related_paths,"
            " display_name, status, fingerprint, caption, thumbnail_key, preview_key,"
            " width, height, size_bytes, mtime, meta, embedding_version, indexed_at, error)"
            " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " on conflict(id) do update set"
            " workspace_id=excluded.workspace_id, kind=excluded.kind,"
            " primary_path=excluded.primary_path, related_paths=excluded.related_paths,"
            " display_name=excluded.display_name, status=excluded.status,"
            " fingerprint=excluded.fingerprint, caption=excluded.caption,"
            " thumbnail_key=excluded.thumbnail_key, preview_key=excluded.preview_key,"
            " width=excluded.width, height=excluded.height, size_bytes=excluded.size_bytes,"
            " mtime=excluded.mtime, meta=excluded.meta,"
            " embedding_version=excluded.embedding_version, indexed_at=excluded.indexed_at,"
            " error=excluded.error, vlm_version=NULL, vlm_confidence=NULL",
            (
                record.id,
                record.workspace_id,
                record.kind,
                record.primary_path,
                json.dumps(record.related_paths, ensure_ascii=False),
                record.display_name,
                record.status,
                record.fingerprint,
                record.caption,
                record.thumbnail_key,
                record.preview_key,
                record.width,
                record.height,
                record.size_bytes,
                record.mtime,
                json.dumps(record.meta, ensure_ascii=False),
                record.embedding_version,
                record.indexed_at,
                record.error,
            ),
        )
        conn.execute("delete from asset_files where asset_id = ?", (record.id,))
        conn.executemany(
            "insert into asset_files (asset_id, path, size, mtime, hash) values (?, ?, ?, ?, ?)",
            [
                (record.id, stat.path, stat.size, stat.mtime, None)
                for stat in files
            ],
        )


def delete_assets(db: Database, ids: Sequence[str]) -> None:
    if not ids:
        return
    placeholders = ",".join("?" for _ in ids)
    with db.connect() as conn:
        conn.execute(f"delete from assets where id in ({placeholders})", tuple(ids))


def get_asset(db: Database, asset_id: str) -> AssetRecord:
    with db.connect() as conn:
        row = conn.execute("select * from assets where id = ?", (asset_id,)).fetchone()
    if row is None:
        raise AssetNotFound(asset_id)
    return _row_to_record(row)


def list_assets_of_workspace(db: Database, workspace_id: str) -> list[AssetRecord]:
    with db.connect() as conn:
        rows = conn.execute(
            "select * from assets where workspace_id = ?",
            (workspace_id,),
        ).fetchall()
    return [_row_to_record(row) for row in rows]


def get_asset_card(db: Database, asset_id: str) -> AssetCard | None:
    return get_asset_cards(db, [asset_id]).get(asset_id)


def get_asset_cards(db: Database, asset_ids: Sequence[str]) -> dict[str, AssetCard]:
    if not asset_ids:
        return {}
    placeholders = ",".join("?" for _ in asset_ids)
    with db.connect() as conn:
        rows = conn.execute(
            "select a.* from assets a join workspaces w on w.id = a.workspace_id"
            f" where a.id in ({placeholders}) and w.enabled = 1",
            tuple(asset_ids),
        ).fetchall()
    return {row["id"]: _row_to_card(row) for row in rows}


def asset_files_of(db: Database, asset_id: str) -> list[FileStat]:
    with db.connect() as conn:
        rows = conn.execute(
            "select path, size, mtime from asset_files where asset_id = ? order by path",
            (asset_id,),
        ).fetchall()
    return [FileStat(row["path"], row["size"], row["mtime"]) for row in rows]


def list_asset_cards(
    db: Database,
    *,
    kinds: frozenset[str] | None,
    workspace_id: str | None,
    only_ready: bool,
    offset: int,
    limit: int,
    min_size: int | None = None,
    max_size: int | None = None,
) -> tuple[list[AssetCard], int]:
    clauses = ["w.enabled = 1"]
    params: list = []
    if kinds:
        placeholders = ",".join("?" for _ in kinds)
        clauses.append(f"a.kind IN ({placeholders})")
        params.extend(sorted(kinds))
    if workspace_id is not None:
        clauses.append("a.workspace_id = ?")
        params.append(workspace_id)
    if only_ready:
        clauses.append("a.status = 'ready'")
    if min_size is not None or max_size is not None:
        clauses.append("(a.width IS NOT NULL OR a.height IS NOT NULL)")
        edge = "max(coalesce(a.width, 0), coalesce(a.height, 0))"
        if min_size is not None:
            clauses.append(f"{edge} >= ?")
            params.append(min_size)
        if max_size is not None:
            clauses.append(f"{edge} <= ?")
            params.append(max_size)
    where = " and ".join(clauses)

    with db.connect() as conn:
        total = conn.execute(
            f"select count(*) from assets a join workspaces w on w.id = a.workspace_id where {where}",
            tuple(params),
        ).fetchone()[0]
        rows = conn.execute(
            "select a.* from assets a join workspaces w on w.id = a.workspace_id"
            f" where {where} order by a.indexed_at desc, a.id limit ? offset ?",
            (*params, limit, offset),
        ).fetchall()
    return [_row_to_card(row) for row in rows], total


def assets_without_embeddings(db: Database, limit: int) -> list[AssetRecord]:
    with db.connect() as conn:
        rows = conn.execute(
            "select * from assets where embedding_version is null order by indexed_at limit ?",
            (limit,),
        ).fetchall()
    return [_row_to_record(row) for row in rows]


def count_assets_without_embeddings(db: Database) -> int:
    with db.connect() as conn:
        row = conn.execute(
            "select count(*) from assets where embedding_version is null"
        ).fetchone()
    return int(row[0])


def assets_without_embeddings_after(
    db: Database, after_id: str | None, limit: int
) -> list[AssetRecord]:
    with db.connect() as conn:
        if after_id is None:
            rows = conn.execute(
                "select * from assets where embedding_version is null"
                " order by id limit ?",
                (limit,),
            ).fetchall()
        else:
            rows = conn.execute(
                "select * from assets where embedding_version is null and id > ?"
                " order by id limit ?",
                (after_id, limit),
            ).fetchall()
    return [_row_to_record(row) for row in rows]


def update_asset_meta(db: Database, asset_id: str, meta: dict) -> None:
    with db.connect() as conn:
        conn.execute(
            "update assets set meta = ? where id = ?",
            (json.dumps(meta, ensure_ascii=False), asset_id),
        )


def mark_embedded_many(db: Database, asset_ids: Sequence[str], version: str) -> None:
    if not asset_ids:
        return
    with db.connect() as conn:
        conn.executemany(
            "update assets set embedding_version = ? where id = ?",
            [(version, asset_id) for asset_id in asset_ids],
        )


def clear_embedding_versions(db: Database) -> int:
    """清除全部向量标记，供向量表重建后重新补算。返回受影响的素材数。"""
    with db.connect() as conn:
        cursor = conn.execute(
            "update assets set embedding_version = null where embedding_version is not null"
        )
        return cursor.rowcount


def set_asset_vlm(
    db: Database,
    asset_id: str,
    meta: dict,
    caption: str,
    version: str,
    confidence: float,
) -> None:
    with db.connect() as conn:
        conn.execute(
            "update assets set meta = ?, caption = ?, vlm_version = ?,"
            " vlm_confidence = ? where id = ?",
            (json.dumps(meta, ensure_ascii=False), caption, version, confidence, asset_id),
        )


def _vlm_clauses(
    version: str, workspace_id: str | None
) -> tuple[list[str], list]:
    clauses = [
        "a.status = 'ready'",
        "w.enabled = 1",
        "(a.vlm_version is null or a.vlm_version != ?)",
    ]
    params: list = [version]
    if workspace_id is not None:
        clauses.append("a.workspace_id = ?")
        params.append(workspace_id)
    return clauses, params


def list_vlm_candidates(
    db: Database,
    version: str,
    workspace_id: str | None = None,
    limit: int = 1000,
) -> list[AssetRecord]:
    clauses, params = _vlm_clauses(version, workspace_id)
    sql = (
        "select a.* from assets a join workspaces w on w.id = a.workspace_id"
        f" where {' and '.join(clauses)} order by a.indexed_at desc limit ?"
    )
    params.append(limit)
    with db.connect() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return [_row_to_record(row) for row in rows]


def count_vlm_candidates(
    db: Database, version: str, workspace_id: str | None = None
) -> int:
    clauses, params = _vlm_clauses(version, workspace_id)
    sql = (
        "select count(*) as total from assets a"
        " join workspaces w on w.id = a.workspace_id"
        f" where {' and '.join(clauses)}"
    )
    with db.connect() as conn:
        return int(conn.execute(sql, tuple(params)).fetchone()["total"])