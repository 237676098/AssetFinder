import { Progress, Space, Spin, Typography } from "antd";

import type { ActivityTask } from "../../../../shared/types";
import { phaseLabel, stepLabel } from "./activityLabels";

export function TaskProgress({ task }: { task: ActivityTask }) {
  const percent =
    task.total && task.total > 0
      ? Math.min(100, Math.round((task.done / task.total) * 100))
      : null;
  const detail = [
    task.phase ? phaseLabel(task.phase) : null,
    task.step ? stepLabel(task.step) : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <Space direction="vertical" size={2} style={{ width: "100%" }}>
      <Typography.Text type="secondary">{detail || "进行中…"}</Typography.Text>
      {percent !== null ? (
        <Progress percent={percent} size="small" />
      ) : task.state === "running" ? (
        <Spin size="small" />
      ) : null}
      {task.item ? (
        <Typography.Text type="secondary" ellipsis>
          当前：{task.item}
        </Typography.Text>
      ) : null}
      {task.failed > 0 ? (
        <Typography.Text type="danger">{task.failed} 个失败</Typography.Text>
      ) : null}
    </Space>
  );
}