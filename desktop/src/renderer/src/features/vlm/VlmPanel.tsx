import { Button, Progress, Space, Tag, Typography } from "antd";

import { createApiClient } from "../../shared/apiClient";
import { formatBytes } from "../../shared/formatBytes";
import { useVlmStatus } from "./useVlmStatus";

const client = createApiClient(
  window.assetfinder.engine.baseUrl,
  window.assetfinder.engine.token,
);

const STATES: Record<string, string> = {
  missing: "未下载",
  downloading: "下载中",
  paused: "已暂停",
  ready: "已就绪",
  error: "失败",
};

const RUNTIMES: Record<string, string> = {
  stopped: "未启动",
  loading: "加载中",
  ready: "运行中",
  error: "启动失败",
};

export function VlmPanel() {
  const status = useVlmStatus();
  if (!status) {
    return null;
  }

  const downloadAction = () => {
    if (status.state === "downloading") {
      return client.post("/api/vlm/download/pause");
    }
    if (status.state === "missing") {
      return client.post("/api/vlm/download");
    }
    return client.post("/api/vlm/download/retry");
  };

  return (
    <Space direction="vertical" style={{ width: "100%" }} size={8}>
      <Typography.Text strong>{status.name}</Typography.Text>
      <Space wrap>
        <Tag color={status.state === "ready" ? "green" : "orange"}>
          {STATES[status.state] ?? status.state}
        </Tag>
        <Typography.Text type="secondary">
          {formatBytes(status.downloaded)} / {formatBytes(status.total)}
        </Typography.Text>
      </Space>
      <Typography.Text type="secondary">
        视觉标注运行时：{RUNTIMES[status.runtime] ?? status.runtime}
      </Typography.Text>
      {status.state === "downloading" ? (
        <Progress
          percent={
            status.total ? Math.round((status.downloaded / status.total) * 100) : 0
          }
          size="small"
        />
      ) : null}
      {status.error ? (
        <Typography.Text type="danger">{status.error}</Typography.Text>
      ) : null}
      <Space wrap>
        <Button
          disabled={status.state === "ready"}
          onClick={() => void downloadAction()}
        >
          {status.state === "downloading"
            ? "暂停下载"
            : status.state === "missing"
              ? "下载 VLM"
              : "重试下载"}
        </Button>
        {status.annotating ? (
          <>
            <Button
              onClick={() =>
                void client.post(
                  status.paused ? "/api/vlm/resume" : "/api/vlm/pause",
                )
              }
            >
              {status.paused ? "继续" : "暂停标注"}
            </Button>
            <Button danger onClick={() => void client.post("/api/vlm/stop")}>
              停止
            </Button>
          </>
        ) : (
          <Button
            type="primary"
            disabled={status.state !== "ready"}
            onClick={() => void client.post("/api/vlm/annotate", {})}
          >
            开始标注
          </Button>
        )}
      </Space>
      {status.annotate_total ? (
        <Space direction="vertical" style={{ width: "100%" }}>
          <Progress
            percent={Math.round(
              (status.done / Math.max(status.annotate_total, 1)) * 100,
            )}
            size="small"
          />
          <Typography.Text type="secondary">
            已标注 {status.done} / {status.annotate_total}
          </Typography.Text>
        </Space>
      ) : null}
      {status.annotate_error ? (
        <Typography.Text type="danger">{status.annotate_error}</Typography.Text>
      ) : null}
      <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
        首次需下载约 2.7GB 的本地视觉模型；标注在后台运行，可暂停或停止。标注后的主体、
        视角、摆放方式和检索标签会参与搜索与软筛选。
      </Typography.Paragraph>
    </Space>
  );
}