import threading

import pytest
from assetfinder.core.tasks import (
    Pipeline,
    Stage,
    TaskActionUnavailable,
    TaskCanceled,
    TaskCenter,
    TaskPaused,
    TaskSpec,
)


def test_task_runs_and_moves_to_recent():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    started = threading.Event()

    def worker(task):
        task.enter_stage("process")
        task.set_total(3)
        task.set_item("a")
        task.advance()
        started.set()

    ctx = center.submit(TaskSpec(kind="index_scan", worker=worker))
    assert started.wait(2)
    assert center.wait_until_terminal(ctx.id, 2)
    snap = center.snapshot()
    assert snap["active"] == []
    assert snap["recent"][0]["state"] == "succeeded"
    assert snap["recent"][0]["done"] == 1
    assert snap["recent"][0]["total"] == 3
    center.shutdown()


def test_failure_records_error_and_keeps_recent():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)

    def worker(task):
        raise ValueError("boom")

    ctx = center.submit(TaskSpec(kind="model_prepare", worker=worker))
    assert center.wait_until_terminal(ctx.id, 2)
    task = center.snapshot()["recent"][0]
    assert task["state"] == "failed"
    assert "boom" in task["error"]
    center.shutdown()


def test_recent_is_bounded():
    center = TaskCenter(lambda *_: None, max_recent=3, throttle_seconds=0)
    for _ in range(5):
        ctx = center.submit(TaskSpec(kind="embedding_backfill", worker=lambda task: None))
        assert center.wait_until_terminal(ctx.id, 2)
    assert len(center.snapshot()["recent"]) == 3
    center.shutdown()


def test_pause_blocks_checkpoint_and_resume_releases():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    proceed = threading.Event()
    done = threading.Event()

    def worker(task):
        proceed.wait(2)
        task.checkpoint()
        done.set()

    ctx = center.submit(TaskSpec(kind="index_scan", worker=worker, can_pause=True))
    center.pause(ctx.id)
    proceed.set()
    assert not done.wait(0.1)
    assert center.snapshot()["active"][0]["state"] == "paused"
    center.resume(ctx.id)
    assert done.wait(2)
    assert center.wait_until_terminal(ctx.id, 2)
    center.shutdown()


def test_poll_raises_paused_then_canceled():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    seen = []
    ready = threading.Event()
    go = threading.Event()
    after_poll = threading.Event()

    def worker(task):
        ready.set()
        go.wait(2)
        try:
            task.poll()
        except TaskPaused:
            seen.append("paused")
        after_poll.set()
        try:
            task.wait_until_resumed()
            task.poll()
        except TaskCanceled:
            seen.append("canceled")

    ctx = center.submit(TaskSpec(kind="model_prepare", worker=worker, can_pause=True))
    assert ready.wait(2)
    center.pause(ctx.id)
    go.set()
    assert after_poll.wait(2)
    center.cancel(ctx.id)
    assert center.wait_until_terminal(ctx.id, 2)
    assert seen == ["paused", "canceled"]
    center.shutdown()


def test_unsupported_action_is_rejected():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    ready = threading.Event()
    release = threading.Event()

    def worker(task):
        task.enter_stage("load", can_pause=False, can_cancel=False)
        ready.set()
        release.wait(2)

    ctx = center.submit(TaskSpec(kind="model_prepare", worker=worker, can_pause=True))
    assert ready.wait(2)
    with pytest.raises(TaskActionUnavailable):
        center.pause(ctx.id)
    with pytest.raises(TaskActionUnavailable):
        center.cancel(ctx.id)
    release.set()
    assert center.wait_until_terminal(ctx.id, 2)
    center.shutdown()


def test_cancel_after_worker_returns_marks_canceled():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    ready = threading.Event()
    release = threading.Event()

    def worker(task):
        ready.set()
        release.wait(2)

    ctx = center.submit(TaskSpec(kind="model_prepare", worker=worker, can_cancel=True))
    assert ready.wait(2)
    center.cancel(ctx.id)
    assert center.snapshot()["active"][0]["state"] == "canceling"
    release.set()
    assert center.wait_until_terminal(ctx.id, 2)
    assert center.snapshot()["recent"][0]["state"] == "canceled"
    center.shutdown()


def test_serial_group_queues_and_runs_next():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    release = threading.Event()
    order = []

    def first(task):
        release.wait(2)
        order.append("first")

    def second(task):
        order.append("second")

    a = center.submit(TaskSpec(kind="index_scan", worker=first, serial_group="index", dedupe_key="w"))
    b = center.submit(TaskSpec(kind="index_scan", worker=second, serial_group="index", dedupe_key="w2"))
    assert center.snapshot()["active"][1]["state"] == "queued"
    release.set()
    assert center.wait_until_terminal(a.id, 2)
    assert center.wait_until_terminal(b.id, 2)
    assert order == ["first", "second"]
    center.shutdown()


def test_queued_duplicate_is_coalesced():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    release = threading.Event()

    def first(task):
        release.wait(2)

    a = center.submit(TaskSpec(kind="index_scan", worker=first, serial_group="index", dedupe_key="w"))
    b = center.submit(TaskSpec(kind="index_scan", worker=lambda t: None, serial_group="index", dedupe_key="w"))
    c = center.submit(TaskSpec(kind="index_scan", worker=lambda t: None, serial_group="index", dedupe_key="w"))
    assert b.id == c.id
    assert len([t for t in center.snapshot()["active"] if t["state"] == "queued"]) == 1
    release.set()
    assert center.wait_until_terminal(a.id, 2)
    assert center.wait_until_terminal(b.id, 2)
    center.shutdown()


def test_queued_task_stays_queued_while_active_paused():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    proceed = threading.Event()
    go = threading.Event()

    def active(task):
        proceed.wait(2)
        task.checkpoint()
        go.set()

    a = center.submit(TaskSpec(kind="index_scan", worker=active, serial_group="index", can_pause=True))
    b = center.submit(TaskSpec(kind="index_scan", worker=lambda t: None, serial_group="index"))
    center.pause(a.id)
    assert center.snapshot()["active"][1]["state"] == "queued"
    proceed.set()
    assert not go.wait(0.1)
    center.resume(a.id)
    assert go.wait(2)
    assert center.wait_until_terminal(a.id, 2)
    assert center.wait_until_terminal(b.id, 2)
    center.shutdown()


def test_cancel_subject_cancels_active_and_queued():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    release = threading.Event()

    def active(task):
        release.wait(5)

    a = center.submit(
        TaskSpec(kind="index_scan", worker=active, subject_id="w", serial_group="index", can_cancel=True)
    )
    b = center.submit(
        TaskSpec(kind="index_scan", worker=lambda t: None, subject_id="w", serial_group="index", can_cancel=True)
    )
    canceled = center.cancel_subject("w")
    assert set(canceled) == {a.id, b.id}
    release.set()
    assert center.wait_until_terminal(a.id, 2)
    assert center.wait_until_terminal(b.id, 2)
    center.shutdown()


def test_pipeline_enters_stages_in_order_and_reports_phase():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    visited = []

    def stage_a(state, task):
        visited.append("a")
        state.append(1)

    def stage_b(state, task):
        visited.append("b")
        task.set_progress(1, 2)

    ctx = center.submit(
        TaskSpec(
            kind="index_scan",
            worker=lambda task: Pipeline(
                [Stage("discover", stage_a), Stage("process", stage_b)]
            ).run(task, []),
        )
    )
    assert center.wait_until_terminal(ctx.id, 2)
    assert visited == ["a", "b"]
    task = center.snapshot()["recent"][0]
    assert task["phase"] == "process"
    assert task["done"] == 1 and task["total"] == 2
    center.shutdown()


def test_pipeline_can_be_canceled_between_stages():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)

    def first(state, task):
        center.cancel(task.id)

    def unreachable(state, task):
        raise AssertionError("取消后不应进入后续 Stage")

    ctx = center.submit(
        TaskSpec(
            kind="index_scan",
            worker=lambda task: Pipeline(
                [Stage("discover", first), Stage("process", unreachable)]
            ).run(task, []),
            can_cancel=True,
        )
    )
    assert center.wait_until_terminal(ctx.id, 2)
    assert center.snapshot()["recent"][0]["state"] == "canceled"
    center.shutdown()