import {
  Alert,
  Drawer,
  Empty,
  Flex,
  Progress,
  Spin,
  Tag,
  Typography,
} from "antd";
import { useEffect, useState } from "react";

import type { ActivitySnapshot, ActivityTask } from "../../../../shared/types";
import type { TaskAction } from "./ActivityProvider";
import { TaskControls } from "./TaskControls";
import {
  formatDuration,
  formatElapsed,
  formatEta,
} from "./activitySummary";
import {
  phaseLabel,
  stateLabel,
  stepLabel,
  taskTitle,
  triggerLabel,
} from "./activityLabels";

const STATE_COLORS: Record<string, string> = {
  queued: "default",
  running: "processing",
  paused: "warning",
  canceling: "warning",
  succeeded: "success",
  failed: "error",
  canceled: "default",
};

interface Props {
  open: boolean;
  onClose: () => void;
  activity: ActivitySnapshot;
  onAction: (taskId: string, action: TaskAction) => Promise<void>;
}

function percentOf(task: ActivityTask): number | null {
  if (!task.total || task.total <= 0) {
    return null;
  }
  return Math.min(100, Math.round((task.done / task.total) * 100));
}

function TaskCard({
  task,
  now,
  onAction,
}: {
  task: ActivityTask;
  now: number;
  onAction: (taskId: string, action: TaskAction) => Promise<void>;
}) {
  const percent = percentOf(task);
  const active = ["queued", "running", "paused", "canceling"].includes(task.state);
  const detail = [
    task.phase ? phaseLabel(task.phase) : null,
    task.step ? stepLabel(task.step) : null,
  ]
    .filter(Boolean)
    .join(" · ");
  const started = task.started_at ?? task.queued_at;

  return (
    <Flex
      vertical
      gap={6}
      style={{
        padding: 12,
        border: "1px solid rgba(128,128,128,0.22)",
        borderRadius: 10,
      }}
    >
      <Flex justify="space-between" align="center" gap={8}>
        <Typography.Text strong ellipsis>
          {taskTitle(task)}
        </Typography.Text>
        <Tag color={STATE_COLORS[task.state] ?? "default"}>
          {stateLabel(task.state)}
        </Tag>
      </Flex>
      <Typography.Text type="secondary">
        {triggerLabel(task.trigger)}
        {task.state === "queued" ? " · 等待前一个任务完成" : null}
      </Typography.Text>
      {active && task.state !== "queued" ? (
        <Flex gap={6} align="center">
          {task.state === "canceling" ? null : percent === null ? (
            <Spin size="small" />
          ) : null}
          <Typography.Text>
            {task.state === "canceling" ? "正在停止…" : detail}
          </Typography.Text>
        </Flex>
      ) : null}
      {task.item ? (
        <Typography.Text type="secondary" ellipsis>
          当前：{task.item}
        </Typography.Text>
      ) : null}
      {percent !== null ? (
        <Progress
          percent={percent}
          size="small"
          status={task.state === "failed" ? "exception" : undefined}
        />
      ) : null}
      {percent === null && active && task.state !== "queued" && task.done > 0 ? (
        <Typography.Text type="secondary">
          {task.phase === "discover"
            ? `已扫描 ${task.done.toLocaleString("zh-CN")} 个文件`
            : `已处理 ${task.done.toLocaleString("zh-CN")} 项`}
        </Typography.Text>
      ) : null}
      {active ? (
        <Typography.Text type="secondary">
          {[
            task.state === "running" ? formatElapsed(task, now) : null,
            task.state === "running" ? formatEta(task, now) : null,
            task.state === "paused" ? formatElapsed(task, now) : null,
            task.failed > 0 ? `${task.failed} 个失败` : null,
          ]
            .filter(Boolean)
            .join(" · ")}
        </Typography.Text>
      ) : (
        <Typography.Text type="secondary">
          {task.finished_at
            ? `完成于 ${new Date(task.finished_at * 1000).toLocaleTimeString("zh-CN", { hour12: false })}`
            : ""}
          {task.finished_at && started
            ? ` · 用时 ${formatDuration(task.finished_at - started)}`
            : ""}
          {task.failed > 0 ? ` · ${task.failed} 个失败` : ""}
        </Typography.Text>
      )}
      {task.error ? <Alert type="error" message={task.error} /> : null}
      <TaskControls task={task} onAction={onAction} />
    </Flex>
  );
}

export function ActivityDrawer({ open, onClose, activity, onAction }: Props) {
  const [now, setNow] = useState(Date.now() / 1000);

  useEffect(() => {
    if (!open) {
      return;
    }
    const timer = window.setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => window.clearInterval(timer);
  }, [open]);

  const failedRecent = activity.recent.filter(
    (task) => task.state === "failed",
  ).length;

  return (
    <Drawer
      title="引擎活动"
      open={open}
      onClose={onClose}
      width={480}
      getContainer={false}
    >
      <Typography.Paragraph type="secondary">
        {activity.active.length > 0
          ? `${activity.active.length} 个任务进行中`
          : "没有正在运行的任务"}
        {failedRecent > 0 ? ` · 最近 ${failedRecent} 个任务失败` : ""}
      </Typography.Paragraph>

      {activity.active.length > 0 ? (
        <Flex vertical gap={10} style={{ marginBottom: 20 }}>
          <Typography.Title level={5} style={{ margin: 0 }}>
            进行中
          </Typography.Title>
          {activity.active.map((task) => (
            <TaskCard
              key={task.id}
              task={task}
              now={now}
              onAction={onAction}
            />
          ))}
        </Flex>
      ) : null}

      {activity.recent.length > 0 ? (
        <Flex vertical gap={10}>
          <Typography.Title level={5} style={{ margin: 0 }}>
            最近
          </Typography.Title>
          {activity.recent.map((task) => (
            <TaskCard
              key={task.id}
              task={task}
              now={now}
              onAction={onAction}
            />
          ))}
        </Flex>
      ) : null}

      {activity.active.length === 0 && activity.recent.length === 0 ? (
        <Empty description="引擎空闲，没有正在运行的任务" />
      ) : null}
    </Drawer>
  );
}