import json
import logging

from ..config import Settings
from ..core.db import Database
from ..core.labels import auto_caption
from ..core.lancedb_store import VectorStore
from ..core.settings_store import get_str, set_str
from ..vlm.annotator import VLM_VERSION

logger = logging.getLogger(__name__)

CAPTION_VERSION = "2026-12-09-no-name-caption-v2"


def migrate_no_name_caption(db: Database, settings: Settings) -> None:
    """清理依赖文件名/目录名/自定义命名的一代 caption 与旧 VLM 标注。

    - 当前版本的 VLM 标注（不含命名提示词）保留；
    - 旧 VLM 标注与词法 caption 一律重写为「素材类型 + 标准动作名」。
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
            vlm_version = row["vlm_version"]
            if vlm_version == VLM_VERSION:
                continue
            meta = json.loads(row["meta"] or "{}")
            caption = auto_caption(row["kind"], meta)
            changed = bool(vlm_version) or (row["caption"] or "") != caption
            if not changed:
                continue
            if vlm_version:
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
        "caption 迁移完成：清理 %s 个资产的命名依赖（含旧 VLM 标注）", len(changed_ids)
    )