import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Collection, Sequence

import lancedb
import pyarrow as pa

TABLE_NAME = "assets"
logger = logging.getLogger(__name__)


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


def _quote(value: str) -> str:
    return value.replace("'", "''")


class VectorStore:
    def __init__(self, uri: Path, dim: int = 512, table_name: str = TABLE_NAME) -> None:
        self._uri = Path(uri)
        self._dim = dim
        self._table_name = table_name
        self._db = lancedb.connect(str(uri))
        self._table = None

    def _open(self):
        if self._table is not None:
            return self._table
        try:
            self._table = self._db.open_table(self._table_name)
        except Exception:
            self._table = None
        return self._table

    def _ensure(self):
        table = self._open()
        if table is None:
            schema = pa.schema(
                [
                    ("asset_id", pa.string()),
                    ("workspace_id", pa.string()),
                    ("kind", pa.string()),
                    ("status", pa.string()),
                    ("vector", pa.list_(pa.float32(), self._dim)),
                ]
            )
            table = self._db.create_table(self._table_name, schema=schema)
            self._table = table
        return table

    def upsert(self, rows: Sequence[VectorRow]) -> None:
        if not rows:
            return
        table = self._ensure()
        ids = ",".join(f"'{_quote(row.asset_id)}'" for row in rows)
        table.delete(f"asset_id IN ({ids})")
        table.add(
            [
                {
                    "asset_id": row.asset_id,
                    "workspace_id": row.workspace_id,
                    "kind": row.kind,
                    "status": row.status,
                    "vector": [float(value) for value in row.vector],
                }
                for row in rows
            ]
        )

    def delete(self, asset_ids: Sequence[str]) -> None:
        if not asset_ids:
            return
        table = self._open()
        if table is None:
            return
        ids = ",".join(f"'{_quote(asset_id)}'" for asset_id in asset_ids)
        table.delete(f"asset_id IN ({ids})")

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
        table = self._open()
        if table is None:
            return []

        clauses = []
        if workspace_ids is not None:
            ids = ",".join(f"'{_quote(value)}'" for value in workspace_ids)
            clauses.append(f"workspace_id IN ({ids})")
        if kinds is not None:
            ids = ",".join(f"'{_quote(value)}'" for value in kinds)
            clauses.append(f"kind IN ({ids})")
        if only_ready:
            clauses.append("status = 'ready'")

        query = table.search([float(value) for value in vector]).metric("cosine").limit(limit)
        if clauses:
            query = query.where(" and ".join(clauses), prefilter=True)
        rows = query.to_list()
        return [
            VectorHit(asset_id=str(row["asset_id"]), score=1.0 - float(row["_distance"]))
            for row in rows
        ]

    def optimize(self) -> None:
        table = self._open()
        if table is None:
            return
        try:
            table.optimize()
        except Exception:
            logger.exception("LanceDB optimize failed")

    def all_vectors(self) -> dict[str, list[float]]:
        table = self._open()
        if table is None:
            return {}
        rows = table.to_arrow().to_pylist()
        return {
            str(row["asset_id"]): [float(value) for value in row["vector"]]
            for row in rows
        }

    def get_vector(self, asset_id: str) -> list[float] | None:
        table = self._open()
        if table is None:
            return None
        rows = (
            table.to_lance()
            .to_table(filter=f"asset_id = '{_quote(asset_id)}'", columns=["vector"])
            .to_pylist()
        )
        if not rows:
            return None
        return [float(value) for value in rows[0]["vector"]]