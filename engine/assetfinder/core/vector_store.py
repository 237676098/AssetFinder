import logging
import shutil
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Collection, Sequence

import sqlite_vec

from assetfinder.core.assets_store import clear_embedding_versions
from assetfinder.core.db import Database
from assetfinder.core.settings_store import get_str, set_str

logger = logging.getLogger(__name__)

TABLES = {"asset_vectors", "caption_vectors"}
VECTOR_STORE_VERSION = "sqlite-vec-v1"


@dataclass(frozen=True)
class VectorRow:
    asset_id: str
    workspace_id: str
    kind: str
    status: str
    vector: list[float]


@dataclass(frozen=True)
class VectorHit:
    asset_id: str
    score: float


def _remove_legacy_dir(legacy: Path) -> None:
    if not legacy.exists():
        return
    try:
        shutil.rmtree(legacy)
        logger.warning("已删除旧 LanceDB 向量目录：%s", legacy)
    except OSError:
        logger.exception("删除旧 LanceDB 目录失败：%s", legacy)


def migrate_vector_store(database: Database, data_dir: Path) -> None:
    """升级到 sqlite-vec 时删除旧 LanceDB 目录并清空向量标记，由补算重算。

    每次启动都会尝试删除旧目录，删除失败只记录日志，下次启动重试；
    版本值仍会写入，避免每次启动都清空全部 embedding_version。
    """
    _remove_legacy_dir(data_dir / "lance")
    old = get_str(database, "vector_store_version")
    if old == VECTOR_STORE_VERSION:
        return
    cleared = clear_embedding_versions(database)
    set_str(database, "vector_store_version", VECTOR_STORE_VERSION)
    logger.warning(
        "向量存储迁移到 sqlite-vec：版本 %s -> %s，清理 %s 个素材的向量标记",
        old or "none",
        VECTOR_STORE_VERSION,
        cleared,
    )


def _serialize(vector: Sequence[float]) -> bytes:
    return sqlite_vec.serialize_float32([float(value) for value in vector])


def _deserialize(blob: bytes) -> list[float]:
    return list(struct.unpack(f"{len(blob) // 4}f", blob))


class VectorStore:
    def __init__(self, database: Database, table_name: str = "asset_vectors") -> None:
        if table_name not in TABLES:
            raise ValueError(f"unsupported vector table: {table_name}")
        self._database = database
        self._table = table_name
        self._search_error_logged = False

    def upsert(
        self,
        rows: Sequence[VectorRow],
        remove_ids: Collection[str] = (),
    ) -> None:
        # 同一批里若出现重复 asset_id（例如重复发现同一素材），后写入的覆盖前一条；
        # 先按 id 去重，避免 vec0 主键冲突导致整批回滚。
        by_id = {row.asset_id: row for row in rows}
        rows = list(by_id.values())
        ids = set(remove_ids) | set(by_id)
        with self._database.connect() as conn:
            if ids:
                conn.executemany(
                    f"delete from {self._table} where asset_id = ?",
                    [(asset_id,) for asset_id in ids],
                )
            if rows:
                conn.executemany(
                    f"insert into {self._table} "
                    "(asset_id, workspace_id, kind, status, embedding) "
                    "values (?, ?, ?, ?, ?)",
                    [
                        (
                            row.asset_id,
                            row.workspace_id,
                            row.kind,
                            row.status,
                            _serialize(row.vector),
                        )
                        for row in rows
                    ],
                )

    def delete(self, asset_ids: Sequence[str]) -> None:
        self.upsert([], remove_ids=asset_ids)

    def search(
        self,
        vector: Sequence[float],
        *,
        workspace_ids: Collection[str] | None,
        kinds: Collection[str] | None,
        only_ready: bool,
        limit: int,
    ) -> list[VectorHit]:
        if workspace_ids is not None and len(workspace_ids) == 0:
            return []
        if kinds is not None and len(kinds) == 0:
            return []
        limit = max(1, int(limit))
        workspace_values = [None] if workspace_ids is None else list(workspace_ids)
        kind_values = [None] if kinds is None else list(kinds)
        scores: dict[str, float] = {}
        try:
            query_blob = _serialize(vector)
            with self._database.connect() as conn:
                for workspace_id in workspace_values:
                    for kind in kind_values:
                        clauses = ["embedding match ?", f"k = {limit}"]
                        params: list[object] = [query_blob]
                        if workspace_id is not None:
                            clauses.append("workspace_id = ?")
                            params.append(workspace_id)
                        if kind is not None:
                            clauses.append("kind = ?")
                            params.append(kind)
                        if only_ready:
                            clauses.append("status = 'ready'")
                        sql = (
                            f"select asset_id, distance from {self._table} "
                            f"where {' and '.join(clauses)} order by distance"
                        )
                        for row in conn.execute(sql, params):
                            asset_id = str(row["asset_id"])
                            score = max(0.0, min(1.0, 1.0 - float(row["distance"])))
                            scores[asset_id] = max(scores.get(asset_id, 0.0), score)
        except Exception:
            if not self._search_error_logged:
                self._search_error_logged = True
                logger.exception(
                    "vector search failed; falling back to keyword search"
                )
            return []
        ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        return [
            VectorHit(asset_id=asset_id, score=score)
            for asset_id, score in ordered[:limit]
        ]

    def get_vector(self, asset_id: str) -> list[float] | None:
        with self._database.connect() as conn:
            row = conn.execute(
                f"select embedding from {self._table} where asset_id = ?",
                (asset_id,),
            ).fetchone()
        if row is None:
            return None
        return _deserialize(row["embedding"])

    def all_vectors(self) -> dict[str, list[float]]:
        with self._database.connect() as conn:
            rows = conn.execute(
                f"select asset_id, embedding from {self._table}"
            ).fetchall()
        return {
            str(row["asset_id"]): _deserialize(row["embedding"]) for row in rows
        }
