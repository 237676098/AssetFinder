"""测试辅助：同步跑完一次索引任务，避免每个用例重复拼 TaskCenter。"""

from assetfinder.core.tasks import TaskCenter, TaskSpec
from assetfinder.core.workspaces import get_workspace


def scan_workspace_sync(pipeline, db, workspace_id):
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    workspace = get_workspace(db, workspace_id)
    ctx = center.submit(
        TaskSpec(
            kind="index_scan",
            subject_id=workspace.id,
            subject_name=workspace.name,
            serial_group="index",
            dedupe_key=workspace.id,
            can_pause=True,
            can_cancel=True,
            worker=lambda task: pipeline.run(task, workspace),
        )
    )
    assert center.wait_until_terminal(ctx.id, 30)
    center.shutdown()
    return ctx