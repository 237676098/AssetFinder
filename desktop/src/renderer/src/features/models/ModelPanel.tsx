import { Button, message, Space, Tag, Typography } from "antd";
import { useState } from "react";

import { createApiClient } from "../../shared/apiClient";
import { formatBytes } from "../../shared/formatBytes";
import { useActivity } from "../activity/ActivityProvider";
import { TaskControls } from "../activity/TaskControls";
import { TaskProgress } from "../activity/TaskProgress";
import { useModelStatus } from "./useModelStatus";

const client = createApiClient(
  window.assetfinder.engine.baseUrl,
  window.assetfinder.engine.token,
);

const STATES: Record<string, string> = {
  missing: "未下载",
  loading: "加载中",
  ready: "已就绪",
  error: "失败",
};

export function ModelPanel() {
  const models = useModelStatus();
  const model = models[0];
  const { activity, runAction } = useActivity();
  const [busy, setBusy] = useState(false);

  if (!model) {
    return null;
  }

  const activeTask = activity.active.find(
    (task) => task.kind === "model_prepare",
  );
  const failedTask = activity.recent.find(
    (task) => task.kind === "model_prepare" && task.state === "failed",
  );
  const ready = model.state === "ready";
  const error = model.error ?? failedTask?.error ?? null;

  const download = async () => {
    if (busy) {
      return;
    }
    setBusy(true);
    try {
      const result = await client.post<{ started: boolean }>(
        `/api/models/${model.id}/download`,
      );
      if (!result.started) {
        message.info("语义模型已就绪");
      }
    } catch (exc) {
      message.error(exc instanceof Error ? exc.message : "下载语义模型失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Space direction="vertical" style={{ width: "100%" }} size={8}>
      <Typography.Text strong>{model.name}</Typography.Text>
      <Space wrap>
        <Tag color={ready ? "green" : "orange"}>
          {activeTask && model.state !== "error" ? "进行中" : STATES[model.state] ?? model.state}
        </Tag>
        <Typography.Text type="secondary">{formatBytes(model.size)}</Typography.Text>
      </Space>
      {activeTask ? (
        <>
          <TaskProgress task={activeTask} />
          <TaskControls task={activeTask} onAction={runAction} />
        </>
      ) : null}
      {error ? <Typography.Text type="danger">{error}</Typography.Text> : null}
      <Button
        disabled={ready || activeTask !== undefined || busy}
        onClick={() => void download()}
      >
        {ready
          ? "模型已就绪"
          : model.state === "error"
            ? "重新下载"
            : "下载语义模型"}
      </Button>
      <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
        首次需下载约 753MB 的 Chinese-CLIP 模型。未就绪时仍可浏览和关键词检索；
        下载完成后自然语言语义检索与以图搜图可用。
      </Typography.Paragraph>
    </Space>
  );
}