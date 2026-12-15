import logging
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from PIL import Image

from ..config import Settings
from ..core.assets_store import (
    AssetRecord,
    asset_files_of,
    delete_assets,
    list_assets_of_workspace,
    mark_embedded_many,
    save_asset,
)
from ..core.db import Database
from ..core.labels import auto_caption
from ..core.models import FileStat
from ..core.settings_store import get_str, set_str
from ..core.tasks import Pipeline, Stage, TaskCanceled, TaskContext
from ..core.vector_store import VectorRow
from ..core.workspaces import (
    Workspace,
    WorkspaceNotFound,
    get_workspace,
    touch_workspace_scan,
)
from ..search.embedder import EMBEDDING_VERSION
from ..spine_render import SpineRenderer, SpineRenderError
from .apng import is_apng, read_apng_meta
from .fingerprint import asset_id, file_stats, fingerprint_files
from .scanner import DiscoveredAsset, discover_workspace
from .spine import (
    SpineMeta,
    declared_premultiplied_alpha,
    parse_atlas,
    parse_skel_version,
    parse_spine_json,
)
from .thumbnails import (
    make_apng_thumbnail,
    make_image_thumbnail,
    save_png,
    save_webp,
)

logger = logging.getLogger(__name__)

INDEX_VERSION = "2026-12-09-spine-frame-v2"
EMBED_BATCH_SIZE = 256


@dataclass
class IndexRun:
    workspace: Workspace
    assets: list[DiscoveredAsset] = field(default_factory=list)
    existing: dict[str, AssetRecord] = field(default_factory=dict)
    existing_files: dict[str, list[FileStat]] = field(default_factory=dict)
    needs_reindex: bool = False
    seen: set[str] = field(default_factory=set)
    added: int = 0
    updated: int = 0
    deleted: int = 0
    failed: int = 0


def _file_signature(stats: Sequence[FileStat]) -> list[tuple[str, int, float]]:
    return sorted((stat.path, stat.size, round(stat.mtime, 6)) for stat in stats)


def _files_match(stored: Sequence[FileStat], current: Sequence[FileStat]) -> bool:
    return bool(stored) and _file_signature(stored) == _file_signature(current)


def _workspace_exists(db: Database, workspace_id: str) -> bool:
    try:
        get_workspace(db, workspace_id)
        return True
    except WorkspaceNotFound:
        return False


class IndexPipeline:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        publish: Callable[[str, dict], None],
        vectors=None,
        embedder=None,
        caption_vectors=None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._publish = publish
        self._vectors = vectors
        self._caption_vectors = caption_vectors
        self._embedder = embedder
        self._spine_renderer = SpineRenderer(settings.spine_render_service)

    def set_embedder(self, embedder) -> None:
        self._embedder = embedder

    @property
    def embedder_ready(self) -> bool:
        return (
            self._embedder is not None
            and self._vectors is not None
            and getattr(self._embedder, "ready", False)
        )

    def embed_assets(self, records: Sequence[AssetRecord]) -> int:
        if self._vectors is None:
            return 0
        rows: list[VectorRow] = []
        if self.embedder_ready:
            for record in records:
                if not record.thumbnail_key:
                    continue
                thumbnail = self._settings.thumbnails_dir / record.thumbnail_key
                if not thumbnail.is_file():
                    continue
                try:
                    with Image.open(thumbnail) as image:
                        vector = self._embedder.encode_image(image.convert("RGB"))
                except Exception:
                    logger.exception("资产向量化失败：%s", record.primary_path)
                    continue
                rows.append(
                    VectorRow(
                        record.id,
                        record.workspace_id,
                        record.kind,
                        record.status,
                        vector,
                    )
                )
        remove_ids = [record.id for record in records]
        try:
            self._vectors.upsert(rows, remove_ids=remove_ids)
        except Exception:
            logger.exception("向量批量写入失败：%s 条", len(records))
            return 0
        if self._caption_vectors is not None:
            try:
                self._caption_vectors.delete(remove_ids)
            except Exception:
                logger.exception("caption 向量清理失败：%s 条", len(remove_ids))
        try:
            mark_embedded_many(
                self._db, [row.asset_id for row in rows], EMBEDDING_VERSION
            )
        except Exception:
            logger.exception("向量标记写入失败：%s 条", len(rows))
        return len(rows)

    def embed_asset(self, record: AssetRecord) -> bool:
        """临时兼容补算的逐条调用；Task 6 改为批量后删除。"""
        return self.embed_assets([record]) == 1

    def optimize_vectors(self) -> None:
        """SQLite 不需要 compact；Task 6 删除。"""

    def run(self, task: TaskContext, workspace: Workspace) -> None:
        state = IndexRun(workspace=workspace)
        Pipeline(
            [
                Stage("discover", self._discover),
                Stage("process", self._process),
                Stage("finalize", self._finalize),
            ]
        ).run(task, state)
        logger.info(
            "索引完成：%s 新增 %s 更新 %s 删除 %s 失败 %s",
            workspace.name,
            state.added,
            state.updated,
            state.deleted,
            state.failed,
        )

    def _discover(self, run: IndexRun, task: TaskContext) -> None:
        task.set_controls(can_pause=True, can_cancel=True)

        def on_scan(scanned: int) -> None:
            task.set_progress(scanned, None)
            task.checkpoint()

        run.assets = discover_workspace(
            Path(run.workspace.path),
            run.workspace.exclude_globs,
            on_scan=on_scan,
            checkpoint=task.checkpoint,
        )
        run.existing = {
            asset.id: asset
            for asset in list_assets_of_workspace(self._db, run.workspace.id)
        }
        run.existing_files = {
            asset_id_: asset_files_of(self._db, asset_id_)
            for asset_id_ in run.existing
        }
        run.needs_reindex = get_str(self._db, "index_version") != INDEX_VERSION

    def _process(self, run: IndexRun, task: TaskContext) -> None:
        task.set_controls(can_pause=True, can_cancel=True)
        task.set_total(len(run.assets))

        pending: list[AssetRecord] = []
        for discovered_asset in run.assets:
            task.checkpoint()
            task.set_item(discovered_asset.display_name)
            current_id = asset_id(run.workspace.id, discovered_asset.primary_path)
            run.seen.add(current_id)
            current = run.existing.get(current_id)

            try:
                stats = file_stats(discovered_asset)
            except OSError:
                logger.exception("无法读取文件信息：%s", discovered_asset.primary_path)
                stats = []

            files_unchanged = current is not None and _files_match(
                run.existing_files[current_id], stats
            )
            if (
                files_unchanged
                and current.status != "error"
                and (not run.needs_reindex or discovered_asset.kind != "spine")
            ):
                task.advance()
                continue

            failure: Exception | None = None
            try:
                record = self._build_record(
                    run.workspace, discovered_asset, stats, current_id, task
                )
            except Exception as exc:
                logger.exception("资产解析失败：%s", discovered_asset.primary_path)
                record = self._error_record(
                    run.workspace, discovered_asset, stats, current_id, exc
                )
                failure = exc

            task.checkpoint()
            task.set_step("save")
            try:
                save_asset(self._db, record, stats)
            except sqlite3.IntegrityError as exc:
                if not _workspace_exists(self._db, run.workspace.id):
                    raise TaskCanceled from exc
                logger.exception("资产入库失败：%s", discovered_asset.primary_path)
                failure = failure or exc
            except Exception as exc:
                logger.exception("资产入库失败：%s", discovered_asset.primary_path)
                failure = failure or exc
            else:
                if failure is None:
                    if current is None:
                        run.added += 1
                    else:
                        run.updated += 1
                self._publish("asset_changed", {"asset_id": current_id})
                pending.append(record)
                if len(pending) >= EMBED_BATCH_SIZE:
                    task.set_step("embed")
                    self.embed_assets(pending)
                    pending.clear()

            if failure is not None:
                run.failed += 1
                task.add_failed()
            task.advance()

        if pending:
            task.set_step("embed")
            self.embed_assets(pending)

    def _finalize(self, run: IndexRun, task: TaskContext) -> None:
        task.set_controls(can_pause=False, can_cancel=True)
        total = len(run.assets)
        task.set_progress(total, total)

        deleted_ids = sorted(set(run.existing) - run.seen)
        if deleted_ids:
            task.set_step("cleanup")
            task.checkpoint()
            delete_assets(self._db, deleted_ids)
            if self._vectors is not None:
                self._vectors.delete(deleted_ids)
            if self._caption_vectors is not None:
                self._caption_vectors.delete(deleted_ids)
            for deleted_id in deleted_ids:
                self._remove_artifacts(deleted_id)
            run.deleted = len(deleted_ids)

        set_str(self._db, "index_version", INDEX_VERSION)
        touch_workspace_scan(self._db, run.workspace.id, time.time())

    def _build_record(
        self,
        workspace: Workspace,
        discovered: DiscoveredAsset,
        stats: Sequence[FileStat],
        asset_id_: str,
        task: TaskContext,
    ) -> AssetRecord:
        self._remove_artifacts(asset_id_)
        thumb_path = self._settings.thumbnails_dir / f"{asset_id_}.webp"
        preview_path = self._settings.previews_dir / f"{asset_id_}.png"

        task.set_step("parse")
        kind = discovered.kind
        # 发现阶段不打开每个 PNG：大目录里冷读一次代价很高，
        # 而这里本来就要读文件，顺带区分 APNG。
        if (
            kind == "image"
            and discovered.primary_path.suffix.lower() == ".png"
            and is_apng(discovered.primary_path)
        ):
            kind = "apng"

        status = "ready"
        error: str | None = None
        meta: dict = {}
        thumbnail_key: str | None = None
        preview_key: str | None = None
        width: int | None = None
        height: int | None = None

        if kind == "image":
            with Image.open(discovered.primary_path) as image:
                width, height = image.size
            task.set_step("thumbnail")
            thumbnail = make_image_thumbnail(discovered.primary_path)
            save_webp(thumbnail, thumb_path)
            thumbnail_key = thumb_path.name

        elif kind == "apng":
            apng_meta = read_apng_meta(discovered.primary_path)
            with Image.open(discovered.primary_path) as image:
                width, height = image.size
            meta = {
                "frames": apng_meta.frames,
                "duration_ms": apng_meta.duration_ms,
                "loops": apng_meta.loops,
            }
            task.set_step("thumbnail")
            thumbnail = make_apng_thumbnail(discovered.primary_path)
            save_webp(thumbnail, thumb_path)
            thumbnail_key = thumb_path.name

        else:
            spine_meta = self._read_spine_meta(discovered.primary_path)
            meta = {
                "version": spine_meta.version,
                "animations": list(spine_meta.animations),
                "skins": list(spine_meta.skins),
                "slots": list(spine_meta.slots),
                "incomplete_reasons": [],
            }
            atlas_path = next(
                (
                    path
                    for path in discovered.related_paths
                    if path.name.lower().endswith((".atlas", ".atlas.txt"))
                ),
                None,
            )
            if atlas_path is None:
                status = "incomplete"
                meta["incomplete_reasons"].append("缺少 .atlas")
            elif discovered.primary_path.suffix.lower() != ".json":
                status = "incomplete"
                meta["incomplete_reasons"].append(
                    "Spine 二进制 .skel 暂不支持 3.8 Canvas 渲染"
                )
            else:
                try:
                    atlas = parse_atlas(atlas_path)
                except (OSError, ValueError) as exc:
                    atlas = None
                    status = "incomplete"
                    meta["incomplete_reasons"].append(f"无法解析 .atlas：{exc}")

                if atlas is not None and not atlas.regions:
                    status = "incomplete"
                    meta["incomplete_reasons"].append("图集无可用 region")

                if atlas is not None:
                    declared = declared_premultiplied_alpha(atlas)
                    meta["premultiplied_alpha"] = (
                        declared if declared is not None else False
                    )

            if status == "ready" and atlas_path is not None:
                task.set_step("spine_render")
                render_path = self._settings.renders_dir / f"{asset_id_}.png"
                try:
                    render = self._spine_renderer.render(
                        json_path=discovered.primary_path,
                        atlas_path=atlas_path,
                        out_path=render_path,
                        size=512,
                        premultiplied_alpha=meta.get("premultiplied_alpha") is True,
                    )
                    meta["render_path"] = str(render_path)
                    meta["render_animation"] = render.get("animation")
                    meta["render_time"] = render.get("time")
                    meta["render_alpha"] = render.get("alpha")
                    meta["render_max_alpha"] = render.get("maxAlpha")
                    meta["render_candidates"] = render.get("candidates")
                    meta["render_animations"] = render.get("animations", [])
                    task.set_step("thumbnail")
                    with Image.open(render_path) as image:
                        width, height = image.size
                        thumbnail = make_image_thumbnail(render_path)
                        save_webp(thumbnail, thumb_path)
                        thumbnail_key = thumb_path.name
                        save_png(image, preview_path)
                        preview_key = preview_path.name
                except (SpineRenderError, OSError) as exc:
                    status = "incomplete"
                    error = str(exc)
                    meta["incomplete_reasons"].append(f"Spine 渲染失败：{exc}")

        if status == "ready" and thumbnail_key is None:
            status = "error"
            error = error or "无法生成缩略图"

        mtime = max((stat.mtime for stat in stats), default=None)
        size_bytes = sum(stat.size for stat in stats) if stats else None
        return AssetRecord(
            id=asset_id_,
            workspace_id=workspace.id,
            kind=kind,
            primary_path=str(discovered.primary_path),
            related_paths=tuple(str(path) for path in discovered.related_paths),
            display_name=discovered.display_name,
            status=status,
            fingerprint=fingerprint_files(stats),
            caption=auto_caption(kind, meta),
            thumbnail_key=thumbnail_key,
            preview_key=preview_key,
            width=width,
            height=height,
            size_bytes=size_bytes,
            mtime=mtime,
            meta=meta,
            embedding_version=None,
            indexed_at=time.time(),
            error=error,
        )

    @staticmethod
    def _read_spine_meta(primary_path: Path) -> SpineMeta:
        if primary_path.suffix.lower() == ".json":
            return parse_spine_json(primary_path)
        version = parse_skel_version(primary_path)
        return SpineMeta(version=version, animations=(), skins=(), slots=())

    def _error_record(
        self,
        workspace: Workspace,
        discovered: DiscoveredAsset,
        stats: Sequence[FileStat],
        asset_id_: str,
        exc: Exception,
    ) -> AssetRecord:
        self._remove_artifacts(asset_id_)
        try:
            fingerprint = fingerprint_files(stats)
        except OSError:
            fingerprint = ""
        message = f"{type(exc).__name__}: {exc}"
        return AssetRecord(
            id=asset_id_,
            workspace_id=workspace.id,
            kind=discovered.kind,
            primary_path=str(discovered.primary_path),
            related_paths=tuple(str(path) for path in discovered.related_paths),
            display_name=discovered.display_name,
            status="error",
            fingerprint=fingerprint,
            caption=auto_caption(discovered.kind, {}),
            thumbnail_key=None,
            preview_key=None,
            width=None,
            height=None,
            size_bytes=sum(stat.size for stat in stats) if stats else None,
            mtime=max((stat.mtime for stat in stats), default=None),
            meta={"incomplete_reasons": [message]},
            embedding_version=None,
            indexed_at=time.time(),
            error=message,
        )

    def _remove_artifacts(self, asset_id_: str) -> None:
        (self._settings.thumbnails_dir / f"{asset_id_}.webp").unlink(missing_ok=True)
        (self._settings.previews_dir / f"{asset_id_}.png").unlink(missing_ok=True)
        (self._settings.renders_dir / f"{asset_id_}.png").unlink(missing_ok=True)