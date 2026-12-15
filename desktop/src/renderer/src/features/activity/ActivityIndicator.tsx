import {
  CheckCircleOutlined,
  PauseCircleOutlined,
  SyncOutlined,
} from "@ant-design/icons";
import { Badge, Button, Tooltip } from "antd";

import type { ActivitySnapshot } from "../../../../shared/types";
import { summarizeActivity } from "./activitySummary";

interface Props {
  activity: ActivitySnapshot;
  onOpen: () => void;
}

export function ActivityIndicator({ activity, onOpen }: Props) {
  const summary = summarizeActivity(activity);
  const paused =
    activity.active.some((task) => task.state === "paused") &&
    summary.runningCount === 0;
  const icon = summary.runningCount > 0 ? (
    <SyncOutlined spin />
  ) : paused ? (
    <PauseCircleOutlined />
  ) : (
    <CheckCircleOutlined />
  );

  return (
    <Badge dot={summary.hasFailure} offset={[-2, 2]}>
      <Tooltip title="查看引擎活动">
        <Button
          type="text"
          onClick={onOpen}
          icon={icon}
          style={{ color: summary.runningCount > 0 ? "#fff" : "rgba(255,255,255,0.65)" }}
        >
          <span
            style={{
              display: "inline-block",
              maxWidth: 320,
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
              verticalAlign: "middle",
            }}
          >
            {summary.header}
          </span>
        </Button>
      </Tooltip>
    </Badge>
  );
}