import { Flex, Progress, Typography } from "antd";

import type { ActivitySnapshot } from "../../../../shared/types";
import { summarizeActivity } from "../activity/activitySummary";

interface Props {
  activity: ActivitySnapshot;
  onOpen: () => void;
}

export function StatusBar({ activity, onOpen }: Props) {
  const summary = summarizeActivity(activity);
  const primary = activity.active[0];
  const percent =
    primary?.total && primary.total > 0
      ? Math.min(100, Math.round((primary.done / primary.total) * 100))
      : null;

  return (
    <Flex
      align="center"
      gap={12}
      onClick={onOpen}
      style={{
        padding: "8px 16px",
        borderTop: "1px solid rgba(255,255,255,0.08)",
        cursor: "pointer",
      }}
    >
      <Typography.Text type="secondary">{summary.statusBar}</Typography.Text>
      {primary && percent !== null && primary.state === "running" ? (
        <Progress percent={percent} size="small" style={{ width: 180 }} />
      ) : null}
      <Typography.Text type="secondary" style={{ marginLeft: "auto" }}>
        查看任务
      </Typography.Text>
    </Flex>
  );
}