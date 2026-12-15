from ..core.assets_store import (
    assets_without_embeddings_after,
    count_assets_without_embeddings,
)
from ..core.db import Database
from ..core.tasks import TaskCenter, TaskContext, TaskSpec
from .pipeline import IndexPipeline

BATCH_SIZE = 200


class EmbeddingBackfill:
    """模型就绪后为历史素材补算图片向量。"""

    def __init__(self, db: Database, pipeline: IndexPipeline, tasks: TaskCenter) -> None:
        self._db = db
        self._pipeline = pipeline
        self._tasks = tasks

    def request(self) -> TaskContext | None:
        if not self._pipeline.embedder_ready:
            return None
        total = count_assets_without_embeddings(self._db)
        if total == 0:
            return None
        return self._tasks.submit(
            TaskSpec(
                kind="embedding_backfill",
                trigger="model_ready",
                serial_group="embedding_backfill",
                dedupe_key="all",
                can_pause=True,
                can_cancel=True,
                worker=lambda task: self._run(task, total),
            )
        )

    def _run(self, task: TaskContext, total: int) -> None:
        task.set_total(total)
        after_id: str | None = None
        done = 0
        while done < total:
            batch = assets_without_embeddings_after(self._db, after_id, BATCH_SIZE)
            if not batch:
                break
            for record in batch:
                task.checkpoint()
                task.set_item(record.display_name)
            task.set_step("embed")
            embedded = self._pipeline.embed_assets(batch, invalidate_captions=False)
            for _ in batch:
                task.advance()
            for _ in range(len(batch) - embedded):
                task.add_failed()
            done += len(batch)
            after_id = batch[-1].id
        task.set_progress(done, done)