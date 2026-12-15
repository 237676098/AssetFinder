import { Button, Flex, message } from "antd";
import { useState } from "react";

import type { ActivityTask } from "../../../../shared/types";
import type { TaskAction } from "./ActivityProvider";

interface Props {
  task: ActivityTask;
  onAction: (taskId: string, action: TaskAction) => Promise<void>;
}

export function TaskControls({ task, onAction }: Props) {
  const [pending, setPending] = useState<TaskAction | null>(null);
  const canPause = task.state === "running" && task.can_pause;
  const canResume = task.state === "paused";
  const canCancel =
    ["queued", "running", "paused"].includes(task.state) && task.can_cancel;

  if (!canPause && !canResume && !canCancel) {
    return null;
  }

  const run = async (action: TaskAction) => {
    if (pending !== null) {
      return;
    }
    setPending(action);
    try {
      await onAction(task.id, action);
    } catch (error) {
      message.error(error instanceof Error ? error.message : "操作失败");
    } finally {
      setPending(null);
    }
  };

  return (
    <Flex gap={8}>
      {canPause ? (
        <Button size="small" disabled={pending !== null} onClick={() => void run("pause")}>
          暂停
        </Button>
      ) : null}
      {canResume ? (
        <Button size="small" disabled={pending !== null} onClick={() => void run("resume")}>
          继续
        </Button>
      ) : null}
      {canCancel ? (
        <Button
          size="small"
          danger
          disabled={pending !== null}
          onClick={() => void run("cancel")}
        >
          停止
        </Button>
      ) : null}
    </Flex>
  );
}