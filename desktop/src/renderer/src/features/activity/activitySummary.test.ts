import { describe, expect, it } from "vitest";

import type { ActivitySnapshot, ActivityTask } from "../../../../shared/types";
import { summarizeActivity } from "./activitySummary";

const BASE: ActivityTask = {
  id: "t1",
  kind: "index_scan",
  subject_id: "w",
  subject_name: "样例",
  trigger: "startup",
  state: "running",
  phase: "process",
  item: "a",
  step: "thumbnail",
  done: 0,
  total: null,
  failed: 0,
  error: null,
  queued_at: 1000,
  started_at: 1000,
  phase_started_at: 1000,
  finished_at: null,
  can_pause: true,
  can_cancel: true,
  cancel_requested: false,
};

function task(overrides: Partial<ActivityTask>): ActivityTask {
  return { ...BASE, ...overrides };
}

function snapshot(active: ActivityTask[], recent: ActivityTask[] = []): ActivitySnapshot {
  return { active, recent };
}

describe("summarizeActivity", () => {
  it("summarizes indexing progress", () => {
    const summary = summarizeActivity(
      snapshot([task({ phase: "process", done: 123, total: 531 })]),
      1000,
    );
    expect(summary.header).toBe("正在索引 123 / 531");
  });

  it("summarizes discovery by scanned files", () => {
    const summary = summarizeActivity(
      snapshot([task({ phase: "discover", done: 120000, total: null })]),
      1000,
    );
    expect(summary.header).toBe("正在扫描目录 · 12 万文件");
  });

  it("summarizes download percent and verification step", () => {
    expect(
      summarizeActivity(
        snapshot([
          task({ kind: "model_prepare", phase: "download", done: 50, total: 100 }),
        ]),
        1000,
      ).header,
    ).toBe("正在下载模型 50%");
    expect(
      summarizeActivity(
        snapshot([
          task({
            kind: "model_prepare",
            phase: "download",
            step: "verify",
            done: 100,
            total: 100,
          }),
        ]),
        1000,
      ).header,
    ).toBe("正在校验模型文件…");
  });

  it("marks paused and multiple tasks", () => {
    expect(
      summarizeActivity(snapshot([task({ state: "paused" })]), 1000).header,
    ).toBe("已暂停");
    expect(
      summarizeActivity(
        snapshot([
          task({ id: "a", done: 1, total: 2 }),
          task({ id: "b", state: "queued" }),
        ]),
        1000,
      ).header,
    ).toBe("正在索引 1 / 2 · 共 2 项");
  });

  it("computes eta from phase progress", () => {
    const summary = summarizeActivity(
      snapshot([
        task({ phase: "process", done: 100, total: 400, phase_started_at: 1000 }),
      ]),
      1010,
    );
    expect(summary.header).toBe("正在索引 100 / 400 · 预计剩余 30 秒");
  });

  it("handles null totals without an eta", () => {
    const summary = summarizeActivity(
      snapshot([task({ phase: "process", done: 0, total: null })]),
      1000,
    );
    expect(summary.header).toBe("正在索引素材…");
  });

  it("summarizes idle with last index result", () => {
    const summary = summarizeActivity(
      snapshot(
        [],
        [
          task({
            state: "succeeded",
            done: 4,
            total: 4,
            finished_at: 1100,
          }),
        ],
      ),
      1200,
    );
    expect(summary.header).toBe("引擎空闲");
    expect(summary.statusBar).toBe("引擎空闲 · 上次索引 4 个素材");
  });

  it("reports recent failures", () => {
    const summary = summarizeActivity(
      snapshot([], [task({ state: "failed", error: "boom" })]),
      1200,
    );
    expect(summary.hasFailure).toBe(true);
  });
});