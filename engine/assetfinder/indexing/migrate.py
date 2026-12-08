import json
import logging

from ..config import Settings
from ..core.db import Database
from ..core.lancedb_store import VectorStore
from ..core.settings_store import get_str, set_str
from .pipeline import auto_caption

logger = logging.getLogger(__name__)

CAPTION_VERSION = "2026-12-09-no-name-caption"


def migrate_no_name_caption(db: Database, settings: Settings) -> None:
    """一次性清理依赖文件名/目录名的 caption 与旧 VLM 标注。

    文件名/路径不再参与召回后，索引期 caption 只保留素材类型与 Spine 结构名；
    旧 VLM 标注曾把文件名/目录作为弱证据，需作废等待用新 prompt 重新标注。
    """
    if get_str(db, "caption_version") == CAPTION_VERSION:
        return
    with db.connect() as conn:
        rows = conn.execute(
            "select id, kind, meta, caption, vlm_version from assets"
        ).fetchall()

    changed_ids: list[str] = []
    with db.connect() as conn:
        for row in rows:
            meta = json.loads(row["meta"] or "{}")
            caption = auto_caption(row["kind"], meta)
            has_vlm = row["vlm_version"] is not None
            changed = has_vlm or (row["caption"] or "") != caption
            if not changed:
                continue
            meta.pop("vlm", None)
            facets = meta.get("facets")
            if isinstance(facets, dict) and facets.get("source") in {"vlm", "lexicon"}:
                meta.pop("facets", None)
            conn.execute(
                "update assets set caption = ?, meta = ?, vlm_version = NULL,"
                " vlm_confidence = NULL where id = ?",
                (caption, json.dumps(meta, ensure_ascii=False), row["id"]),
            )
            changed_ids.append(row["id"])

    if changed_ids:
        VectorStore(settings.lance_dir, table_name="captions").delete(changed_ids)
    set_str(db, "caption_version", CAPTION_VERSION)
    logger.info(
        "caption 迁移完成：清理 %s 个资产的名称依赖（含旧 VLM 标注）", len(changed_ids)
    )