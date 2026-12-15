import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import type { ActivitySnapshot, ActivityTask } from "../../../../shared/types";
import { ActivityDrawer } from "./ActivityDrawer";

afterEach(cleanup);

const BASE: ActivityTask = {
  id: "run",
  kind: "index_scan",
  subject_id: "w",
  subject_name: "shizi-animation",
  trigger: "startup",
  state: "running",
  phase: "process",
  item: "L_meimao_zhengchang",
  step: "thumbnail",
  done: 123,
  total: 531,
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

beforeAll(() => {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }),
  });
  Object.defineProperty(window, "ResizeObserver", {
    writable: true,
    value: class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  });
});

describe("ActivityDrawer", () => {
  it("renders running, queued and recent tasks with controls", async () => {
    const onAction = vi.fn().mockResolvedValue(undefined);
    const snapshot: ActivitySnapshot = {
      active: [
        task({}),
        task({
          id: "queued",
          subject_name: "public",
          state: "queued",
          phase: null,
          item: null,
          step: null,
          done: 0,
          total: null,
          can_pause: false,
        }),
      ],
      recent: [
        task({
          id: "failed",
          kind: "vlm_annotate",
          subject_name: "Qwen2.5-VL",
          state: "failed",
          phase: "start_runtime",
          item: null,
          step: null,
          done: 0,
          total: 2000,
          error: "运行时启动超时",
          finished_at: 1100,
          can_pause: false,
          can_cancel: false,
        }),
      ],
    };

    render(
      <ActivityDrawer
        open
        onClose={() => {}}
        activity={snapshot}
        onAction={onAction}
      />,
    );

    expect(screen.getByText("索引素材库 · shizi-animation")).toBeTruthy();
    expect(screen.getByText("处理素材 · 生成缩略图")).toBeTruthy();
    expect(screen.getByText("当前：L_meimao_zhengchang")).toBeTruthy();
    expect(screen.getByText("索引素材库 · public")).toBeTruthy();
    expect(screen.getByText("排队中")).toBeTruthy();
    expect(screen.getByText("视觉语义标注 · Qwen2.5-VL")).toBeTruthy();
    expect(screen.getByText("运行时启动超时")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /暂\s*停/ }));
    await waitFor(() => expect(onAction).toHaveBeenCalledWith("run", "pause"));
  });

  it("hides controls the task does not support", () => {
    const snapshot: ActivitySnapshot = {
      active: [task({ can_pause: false, can_cancel: false })],
      recent: [],
    };
    render(
      <ActivityDrawer open onClose={() => {}} activity={snapshot} onAction={vi.fn()} />,
    );
    expect(screen.queryByRole("button", { name: /暂\s*停/ })).not.toBeTruthy();
    expect(screen.queryByRole("button", { name: /停\s*止/ })).not.toBeTruthy();
  });
});