from ..core.db import Database
from ..core.tasks import TaskCenter, TaskContext, TaskSpec
from ..core.workspaces import get_workspace
from .pipeline import IndexPipeline


class IndexService:
    """把素材库扫描提交为任务；并发/排队由 TaskCenter 负责。"""

    def __init__(self, db: Database, pipeline: IndexPipeline, tasks: TaskCenter) -> None:
        self._db = db
        self._pipeline = pipeline
        self._tasks = tasks

    def request_scan(self, workspace_id: str, trigger: str) -> TaskContext:
        workspace = get_workspace(self._db, workspace_id)
        return self._tasks.submit(
            TaskSpec(
                kind="index_scan",
                subject_id=workspace.id,
                subject_name=workspace.name,
                trigger=trigger,
                serial_group="index",
                dedupe_key=workspace.id,
                can_pause=True,
                can_cancel=True,
                worker=lambda task: self._pipeline.run(task, workspace),
            )
        )

    def cancel_subject(self, workspace_id: str) -> list[str]:
        return self._tasks.cancel_subject(workspace_id)