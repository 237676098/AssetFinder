import logging
from dataclasses import dataclass, field

from ..core.assets_store import (
    count_vlm_candidates,
    list_vlm_candidates,
    set_asset_vlm,
)
from ..core.db import Database
from ..core.lancedb_store import VectorRow
from ..core.tasks import Pipeline, Stage, TaskCenter, TaskContext, TaskSpec
from ..search.embedder import Embedder
from .annotator import VLM_VERSION, annotate, merge_annotation
from .manager import VlmManager

logger = logging.getLogger(__name__)

CAPTION_BUFFER_SIZE = 64


@dataclass
class AnnotateRun:
    workspace_id: str | None
    limit: int
    total: int
    base_url: str = ""
    api_key: str = ""
    done: int = 0
    skipped: set[str] = field(default_factory=set)
    caption_buffer: list[VectorRow] = field(default_factory=list)


class VlmAnnotateService:
    """启动运行时并逐项标注素材；进度通过 TaskContext 上报。"""

    def __init__(
        self,
        db: Database,
        settings,
        manager: VlmManager,
        tasks: TaskCenter,
        caption_vectors=None,
        embedder=None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._manager = manager
        self._tasks = tasks
        self._caption_vectors = caption_vectors
        self._embedder = embedder or (lambda: None)

    def start(
        self, workspace_id: str | None = None, limit: int = 2000
    ) -> tuple[bool, str | None]:
        candidates = list_vlm_candidates(
            self._db, VLM_VERSION, workspace_id=workspace_id, limit=1
        )
        if not candidates:
            return False, None
        total = min(
            count_vlm_candidates(self._db, VLM_VERSION, workspace_id),
            limit,
        )
        run = AnnotateRun(workspace_id=workspace_id, limit=limit, total=total)
        ctx = self._tasks.submit(
            TaskSpec(
                kind="vlm_annotate",
                trigger="manual",
                serial_group="vlm_annotate",
                dedupe_key=workspace_id or "all",
                can_pause=True,
                can_cancel=True,
                worker=lambda task: self._run(task, run),
            )
        )
        return True, ctx.id

    def _run(self, task: TaskContext, run: AnnotateRun) -> None:
        Pipeline(
            [
                Stage("start_runtime", self._start_runtime),
                Stage("annotate", self._annotate),
                Stage("flush", self._flush),
            ]
        ).run(task, run)

    def _start_runtime(self, run: AnnotateRun, task: TaskContext) -> None:
        task.set_controls(can_pause=False, can_cancel=True)
        run.base_url = self._manager.wait_until_ready(task)
        run.api_key = self._manager.api_key()

    def _annotate(self, run: AnnotateRun, task: TaskContext) -> None:
        task.set_controls(can_pause=True, can_cancel=True)
        task.set_total(run.total)
        while run.done < run.limit:
            candidates = list_vlm_candidates(
                self._db,
                VLM_VERSION,
                workspace_id=run.workspace_id,
                limit=200,
            )
            candidates = [item for item in candidates if item.id not in run.skipped]
            if not candidates:
                break
            for record in candidates:
                task.checkpoint()
                task.set_item(record.display_name)
                task.set_step("infer")
                try:
                    annotation, caption = annotate(
                        run.base_url, run.api_key, record, self._settings
                    )
                    meta = merge_annotation(record.meta, annotation)
                    set_asset_vlm(
                        self._db,
                        record.id,
                        meta,
                        caption,
                        VLM_VERSION,
                        annotation["confidence"],
                    )
                    task.set_step("caption_embed")
                    self._index_caption(record, caption, run)
                    run.done += 1
                    task.advance()
                    if run.done >= run.limit:
                        break
                except Exception:
                    logger.exception("VLM 标注失败：%s", record.primary_path)
                    run.skipped.add(record.id)
                    task.add_failed()
        task.set_progress(run.done, run.done)

    def _flush(self, run: AnnotateRun, task: TaskContext) -> None:
        task.set_controls(can_pause=False, can_cancel=True)
        task.set_progress(run.done, run.done)
        self._flush_captions(run)

    def _flush_captions(self, run: AnnotateRun) -> None:
        if self._caption_vectors is None or not run.caption_buffer:
            return
        rows, run.caption_buffer = run.caption_buffer, []
        try:
            self._caption_vectors.upsert(rows)
        except Exception:
            logger.exception("VLM caption 向量批量写入失败：%s 条", len(rows))

    def _index_caption(self, record, caption: str, run: AnnotateRun) -> None:
        if self._caption_vectors is None or not caption:
            return
        embedder: Embedder | None = self._embedder()
        if embedder is None or not getattr(embedder, "ready", False):
            return
        try:
            vector = embedder.encode_text(caption)
            run.caption_buffer.append(
                VectorRow(
                    asset_id=record.id,
                    workspace_id=record.workspace_id,
                    kind=record.kind,
                    status=record.status,
                    vector=vector,
                )
            )
            if len(run.caption_buffer) >= CAPTION_BUFFER_SIZE:
                self._flush_captions(run)
        except Exception:
            logger.exception("VLM caption 向量化失败：%s", record.primary_path)