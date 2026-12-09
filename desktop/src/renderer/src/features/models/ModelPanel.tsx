import { Button, Progress, Space, Tag, Typography } from "antd";

import { createApiClient } from "../../shared/apiClient";
import { formatBytes } from "../../shared/formatBytes";
import { useModelStatus } from "./useModelStatus";

const client = createApiClient(
  window.assetfinder.engine.baseUrl,
  window.assetfinder.engine.token,
);

const STATES: Record<string, string> = {
  missing: "未下载",
  downloading: "下载中",
  paused: "已暂停",
  loading: "加载中",
  ready: "已就绪",
  error: "失败",
};

const ACTIONS: Record<string, string> = {
  missing: "下载语义模型",
  downloading: "暂停下载",
  paused: "继续下载",
  loading: "加载中…",
  ready: "模型已就绪",
  error: "重试下载",
};

export function ModelPanel() {
  const models = useModelStatus();
  const model = models[0];
  if (!model) {
    return null;
  }

  const downloadAction = () => {
    if (model.state === "downloading") {
      return client.post(`/api/models/${model.id}/pause`);
    }
    if (model.state === "missing") {
      return client.post(`/api/models/${model.id}/download`);
    }
    return client.post(`/api/models/${model.id}/retry`);
  };

  const ready = model.state === "ready";
  const canInteract = !ready && model.state !== "loading";

  return (
    <Space direction="vertical" style={{ width: "100%" }} size={8}>
      <Typography.Text strong>{model.name}</Typography.Text>
      <Space wrap>
        <Tag color={ready ? "green" : "orange"}>
          {STATES[model.state] ?? model.state}
        </Tag>
        <Typography.Text type="secondary">
          {formatBytes(model.downloaded)} / {formatBytes(model.total)}
        </Typography.Text>
      </Space>
      {model.state === "downloading" ? (
        <Progress
          percent={
            model.total ? Math.round((model.downloaded / model.total) * 100) : 0
          }
          size="small"
        />
      ) : null}
      {model.error ? (
        <Typography.Text type="danger">{model.error}</Typography.Text>
      ) : null}
      <Button disabled={!canInteract} onClick={() => void downloadAction()}>
        {ACTIONS[model.state] ?? "下载语义模型"}
      </Button>
      <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
        首次需下载约 753MB 的 Chinese-CLIP 模型。未就绪时仍可浏览和关键词检索；
        下载完成后自然语言语义检索与以图搜图可用。
      </Typography.Paragraph>
    </Space>
  );
}