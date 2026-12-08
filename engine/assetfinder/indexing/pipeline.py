import logging
import re
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Sequence

from PIL import Image

from ..config import Settings
from ..core.assets_store import (
    AssetRecord,
    asset_files_of,
    assets_without_embeddings,
    delete_assets,
    list_assets_of_workspace,
    mark_embedded,
    save_asset,
)
from ..core.db import Database
from ..core.lancedb_store import VectorRow
from ..core.models import FileStat
from ..core.settings_store import get_str, set_str
from ..core.workspaces import Workspace, get_workspace, touch_workspace_scan
from ..search.embedder import EMBEDDING_VERSION
from .apng import read_apng_meta
from .cocos import cocos_skeleton_uuid, prefab_premultiplied_alpha
from .fingerprint import asset_id, file_stats, fingerprint_files
from .scanner import DiscoveredAsset, discover_workspace
from .spine import (
    SpineMeta,
    detect_premultiplied_alpha,
    parse_atlas,
    parse_skel_version,
    parse_spine_json,
)
from ..spine_render import SpineRenderer, SpineRenderError
from .thumbnails import (
    PreviewError,
    make_apng_thumbnail,
    make_image_thumbnail,
    make_spine_preview,
    make_spine_thumbnail,
    save_png,
    save_webp,
)

logger = logging.getLogger(__name__)

INDEX_VERSION = "2026-12-08-spine-pma-2"

KIND_LABELS = {"image": "静态图片", "apng": "动态图", "spine": "Spine 动画"}


@dataclass(frozen=True)
class ScanSummary:
    workspace_id: str
    discovered: int
    added: int
    updated: int
    deleted: int
    failed: int


@dataclass(frozen=True)
class IndexStatus:
    running: bool
    paused: bool
    workspace_id: str | None
    done: int
    total: int


def _name_tokens(name: str) -> list[str]:
    tokens: list[str] = []
    for part in re.split(r"[^0-9A-Za-z一-鿿]+", name):
        if not part:
            continue
        tokens.extend(
            re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[0-9]+|[A-Z]+|[一-鿿]+", part)
        )
    return tokens


def _file_signature(stats: Sequence[FileStat]) -> list[tuple[str, int, float]]:
    return sorted((stat.path, stat.size, round(stat.mtime, 6)) for stat in stats)


def _files_match(stored: Sequence[FileStat], current: Sequence[FileStat]) -> bool:
    return bool(stored) and _file_signature(stored) == _file_signature(current)


class IndexPipeline:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        publish: Callable[[str, dict], None],
        vectors=None,
        embedder=None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._publish = publish
        self._vectors = vectors
        self._embedder = embedder
        self._spine_renderer = SpineRenderer(settings.spine_render_service)
        self._pause_gate = threading.Event()
        self._pause_gate.set()
        self._status_lock = threading.Lock()
        self._status = IndexStatus(False, False, None, 0, 0)

    def _set_status(self, status: IndexStatus) -> None:
        with self._status_lock:
            self._status = status
        self._publish(
            "index_progress",
            {
                "running": status.running,
                "paused": status.paused,
                "workspace_id": status.workspace_id,
                "done": status.done,
                "total": status.total,
            },
        )

    def status(self) -> IndexStatus:
        with self._status_lock:
            return self._status

    def pause(self) -> None:
        self._pause_gate.clear()
        self._set_status(replace(self.status(), paused=True))

    def resume(self) -> None:
        self._pause_gate.set()
        self._set_status(replace(self.status(), paused=False))

    def set_embedder(self, embedder) -> None:
        self._embedder = embedder

    def _embed_asset(self, record: AssetRecord) -> bool:
        if (
            self._embedder is None
            or self._vectors is None
            or not getattr(self._embedder, "ready", False)
            or not record.thumbnail_key
        ):
            return False
        thumbnail = self._settings.thumbnails_dir / record.thumbnail_key
        if not thumbnail.is_file():
            return False
        try:
            with Image.open(thumbnail) as image:
                vector = self._embedder.encode_image(image.convert("RGB"))
            self._vectors.upsert(
                [
                    VectorRow(
                        asset_id=record.id,
                        workspace_id=record.workspace_id,
                        kind=record.kind,
                        status=record.status,
                        vector=vector,
                    )
                ]
            )
            mark_embedded(self._db, record.id, EMBEDDING_VERSION)
            return True
        except Exception:
            logger.exception("资产向量化失败：%s", record.primary_path)
            return False

    def backfill_embeddings(self) -> int:
        if (
            self._embedder is None
            or self._vectors is None
            or not getattr(self._embedder, "ready", False)
        ):
            return 0
        embedded = 0
        for record in assets_without_embeddings(self._db, 10000):
            if self._embed_asset(record):
                embedded += 1
        self._vectors.optimize()
        return embedded

    def scan_workspace(self, workspace_id: str) -> ScanSummary:
        workspace = get_workspace(self._db, workspace_id)
        discovered = discover_workspace(Path(workspace.path), workspace.exclude_globs)
        prefab_alpha = prefab_premultiplied_alpha(Path(workspace.path))
        existing = {asset.id: asset for asset in list_assets_of_workspace(self._db, workspace_id)}
        existing_files = {
            asset_id_: asset_files_of(self._db, asset_id_)
            for asset_id_ in existing
        }

        needs_reindex = get_str(self._db, "index_version") != INDEX_VERSION
        total = len(discovered)
        done = 0
        added = updated = deleted = failed = 0
        seen: set[str] = set()
        self._set_status(IndexStatus(True, not self._pause_gate.is_set(), workspace_id, 0, total))

        try:
            for discovered_asset in discovered:
                self._pause_gate.wait()
                current_id = asset_id(workspace.id, discovered_asset.primary_path)
                seen.add(current_id)
                current = existing.get(current_id)

                try:
                    stats = file_stats(discovered_asset)
                except OSError:
                    logger.exception("无法读取文件信息：%s", discovered_asset.primary_path)
                    stats = []

                files_unchanged = current is not None and _files_match(
                    existing_files[current_id], stats
                )
                if (
                    files_unchanged
                    and current.status != "error"
                    and (not needs_reindex or discovered_asset.kind != "spine")
                ):
                    done += 1
                    self._set_status(replace(self.status(), done=done))
                    continue

                failure: Exception | None = None
                try:
                    record = self._build_record(
                        workspace, discovered_asset, stats, current_id, prefab_alpha
                    )
                except Exception as exc:
                    logger.exception("资产解析失败：%s", discovered_asset.primary_path)
                    record = self._error_record(workspace, discovered_asset, stats, current_id, exc)
                    failure = exc

                try:
                    save_asset(self._db, record, stats)
                except Exception as exc:
                    logger.exception("资产入库失败：%s", discovered_asset.primary_path)
                    failure = failure or exc
                else:
                    if failure is None:
                        if current is None:
                            added += 1
                        else:
                            updated += 1
                        unchanged = current is not None and _files_match(
                            existing_files[current_id], stats
                        )
                        if (
                            unchanged
                            and current.embedding_version
                            and discovered_asset.kind != "spine"
                        ):
                            mark_embedded(
                                self._db, current_id, current.embedding_version
                            )
                        else:
                            self._embed_asset(record)
                    self._publish("asset_changed", {"asset_id": current_id})

                if failure is not None:
                    failed += 1
                done += 1
                self._set_status(replace(self.status(), done=done))

            deleted_ids = sorted(set(existing) - seen)
            if deleted_ids:
                delete_assets(self._db, deleted_ids)
                for deleted_id in deleted_ids:
                    self._remove_artifacts(deleted_id)
                deleted = len(deleted_ids)

            set_str(self._db, "index_version", INDEX_VERSION)
            if self._vectors is not None:
                self._vectors.optimize()
            touch_workspace_scan(self._db, workspace_id, time.time())
        finally:
            self._set_status(
                IndexStatus(False, False, workspace_id, done, total)
            )

        summary = ScanSummary(workspace_id, total, added, updated, deleted, failed)
        self._publish(
            "index_finished",
            {
                "workspace_id": workspace_id,
                "discovered": total,
                "added": added,
                "updated": updated,
                "deleted": deleted,
                "failed": failed,
            },
        )
        return summary

    def _build_record(
        self,
        workspace: Workspace,
        discovered: DiscoveredAsset,
        stats: Sequence[FileStat],
        asset_id_: str,
        prefab_alpha: dict[str, bool],
    ) -> AssetRecord:
        self._remove_artifacts(asset_id_)
        thumb_path = self._settings.thumbnails_dir / f"{asset_id_}.webp"
        preview_path = self._settings.previews_dir / f"{asset_id_}.png"

        status = "ready"
        error: str | None = None
        meta: dict = {}
        thumbnail_key: str | None = None
        preview_key: str | None = None
        width: int | None = None
        height: int | None = None

        if discovered.kind == "image":
            with Image.open(discovered.primary_path) as image:
                width, height = image.size
            thumbnail = make_image_thumbnail(discovered.primary_path)
            save_webp(thumbnail, thumb_path)
            thumbnail_key = thumb_path.name

        elif discovered.kind == "apng":
            apng_meta = read_apng_meta(discovered.primary_path)
            with Image.open(discovered.primary_path) as image:
                width, height = image.size
            meta = {
                "frames": apng_meta.frames,
                "duration_ms": apng_meta.duration_ms,
                "loops": apng_meta.loops,
            }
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
                    declared = {
                        page.premultiplied
                        for page in atlas.pages
                        if page.premultiplied is not None
                    }
                    skeleton_uuid = cocos_skeleton_uuid(discovered.primary_path)
                    if declared:
                        alpha = True in declared
                    elif skeleton_uuid in prefab_alpha:
                        alpha = prefab_alpha[skeleton_uuid]
                    elif prefab_alpha:
                        # Cocos 工程通常在 prefab 中开启预乘；无引用记录的贴图沿用该默认。
                        alpha = True
                    else:
                        alpha = detect_premultiplied_alpha(
                            atlas, atlas_path.parent
                        )
                    meta["premultiplied_alpha"] = alpha

            if status == "ready" and atlas_path is not None:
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
                    meta["render_animations"] = render.get("animations", [])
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
            kind=discovered.kind,
            primary_path=str(discovered.primary_path),
            related_paths=tuple(str(path) for path in discovered.related_paths),
            display_name=discovered.display_name,
            status=status,
            fingerprint=fingerprint_files(stats),
            caption=self._caption(workspace, discovered, meta),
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

    def _caption(self, workspace: Workspace, discovered: DiscoveredAsset, meta: dict) -> str:
        pieces = [KIND_LABELS[discovered.kind], discovered.display_name]
        pieces.extend(_name_tokens(discovered.display_name))
        try:
            relative = discovered.primary_path.parent.relative_to(workspace.path)
            pieces.extend(part for part in relative.parts if part not in (".", ""))
        except ValueError:
            pass
        for key in ("animations", "skins", "slots"):
            pieces.extend(meta.get(key, []))
        return " ".join(dict.fromkeys(piece for piece in pieces if piece))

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
            caption=f"{KIND_LABELS[discovered.kind]} {discovered.display_name}",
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