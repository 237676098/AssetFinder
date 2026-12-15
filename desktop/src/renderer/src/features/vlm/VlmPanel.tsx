import { Button, message, Space, Tag, Typography } from "antd";
import { useState } from "react";

import { createApiClient } from "../../shared/apiClient";
import { formatBytes } from "../../shared/formatBytes";
import { useActivity } from "../activity/ActivityProvider";
import { TaskControls } from "../activity/TaskControls";
import { TaskProgress } from "../activity/TaskProgress";
import { useVlmStatus } from "./useVlmStatus";

const client = createApiClient(
  window.assetfinder.engine.baseUrl,
  window.assetfinder.engine.token,
);

const STATES: Record<string, string> = {
  missing: "未下载",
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
  const { activity, runAction } = useActivity();
  const [busy, setBusy] = useState(false);

  if (!status) {
    return null;
  }

  const prepareTask = activity.active.find((task) => task.kind === "vlm_prepare");
  const annotateTask = activity.active.find((task) => task.kind === "vlm_annotate");
  const failedAnnotate = activity.recent.find(
    (task) => task.kind === "vlm_annotate" && task.state === "failed",
  );
  const failedPrepare = activity.recent.find(
    (task) => task.kind === "vlm_prepare" && task.state === "failed",
  );
  const ready = status.state === "ready";
  const error =
    status.error ?? failedAnnotate?.error ?? failedPrepare?.error ?? null;

  const download = async () => {
    if (busy) {
      return;
    }
    setBusy(true);
    try {
      const result = await client.post<{ started: boolean }>("/api/vlm/download");
      if (!result.started) {
        message.info("视觉模型已就绪");
      }
    } catch (exc) {
      message.error(exc instanceof Error ? exc.message : "下载视觉模型失败");
    } finally {
      setBusy(false);
    }
  };

  const startAnnotate = async () => {
    if (busy) {
      return;
    }
    setBusy(true);
    try {
      const result = await client.post<{ started: boolean }>(
        "/api/vlm/annotate",
        {},
      );
      if (!result.started) {
        message.info({
          content: "暂无可标注的素材，请先等待素材索引完成。",
          key: "vlm-annotate-empty",
        });
      } else {
        message.success({
          content: "已开始标注，可在顶部“引擎活动”查看进度",
          key: "vlm-annotate-started",
        });
      }
    } catch (exc) {
      message.error(exc instanceof Error ? exc.message : "开始标注失败");
    } finally {
      setBusy(false);
    }
  };

  const stopRuntime = async () => {
    if (busy) {
      return;
    }
    setBusy(true);
    try {
      await client.post("/api/vlm/runtime/stop");
    } catch (exc) {
      message.error(exc instanceof Error ? exc.message : "停止视觉模型失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Space direction="vertical" style={{ width: "100%" }} size={8}>
      <Typography.Text strong>{status.name}</Typography.Text>
      <Space wrap>
        <Tag color={ready ? "green" : "orange"}>
          {prepareTask && status.state !== "error"
            ? "进行中"
            : STATES[status.state] ?? status.state}
        </Tag>
        <Typography.Text type="secondary">{formatBytes(status.size)}</Typography.Text>
      </Space>
      <Typography.Text type="secondary">
        视觉标注运行时：{RUNTIMES[status.runtime] ?? status.runtime}
      </Typography.Text>

      {prepareTask ? (
        <>
          <TaskProgress task={prepareTask} />
          <TaskControls task={prepareTask} onAction={runAction} />
        </>
      ) : null}
      {annotateTask ? (
        <>
          <TaskProgress task={annotateTask} />
          <TaskControls task={annotateTask} onAction={runAction} />
        </>
      ) : null}

      {error ? <Typography.Text type="danger">{error}</Typography.Text> : null}

      <Space wrap>
        {prepareTask ? null : (
          <Button disabled={ready || busy} onClick={() => void download()}>
            {ready
              ? "视觉模型已就绪"
              : status.state === "error"
                ? "重新下载视觉模型"
                : "下载视觉模型"}
          </Button>
        )}
        {annotateTask ? null : (
          <Button
            type="primary"
            disabled={!ready || prepareTask !== undefined || busy}
            onClick={() => void startAnnotate()}
          >
            开始标注
          </Button>
        )}
        {status.runtime !== "stopped" && !annotateTask ? (
          <Button onClick={() => void stopRuntime()}>停止运行时</Button>
        ) : null}
      </Space>

      <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
        首次需下载约 2.7GB 的本地视觉模型；标注在后台运行，可暂停或停止。标注后的主体、
        视角、摆放方式和检索标签会参与搜索与软筛选。
      </Typography.Paragraph>
    </Space>
  );
}