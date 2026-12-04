import { useQuery } from "@tanstack/react-query";
import { Alert, Card, Layout, Space, Tag, Typography } from "antd";

import { buildApiUrl } from "../../../shared/api";
import type { SessionInfo } from "../../../shared/types";

const MODEL_LABELS: Record<string, string> = {
  missing: "未下载",
  downloading: "下载中",
  paused: "已暂停",
  verifying: "校验中",
  loading: "加载中",
  ready: "已就绪",
  error: "异常",
};

export function App() {
  const engine = window.assetfinder.engine;
  const session = useQuery<SessionInfo>({
    queryKey: ["session"],
    queryFn: async () => {
      const response = await fetch(
        buildApiUrl(engine.baseUrl, "/api/session", engine.token),
      );
      if (!response.ok) {
        throw new Error(`引擎响应 ${response.status}`);
      }
      return response.json();
    },
  });

  return (
    <Layout style={{ height: "100%" }}>
      <Layout.Header style={{ display: "flex", alignItems: "center", gap: 16 }}>
        <Typography.Title level={4} style={{ margin: 0 }}>
          AssetFinder
        </Typography.Title>
        <Typography.Text type="secondary">本地多模态素材检索</Typography.Text>
      </Layout.Header>
      <Layout.Content style={{ padding: 24 }}>
        {session.isPending ? (
          <Card loading />
        ) : session.isError ? (
          <Alert
            type="error"
            showIcon
            message="无法连接本地引擎"
            description={session.error.message}
          />
        ) : (
          <Card>
            <Space direction="vertical" size={12}>
              <Typography.Text>
                引擎已连接 · 版本 {session.data.version}
              </Typography.Text>
              <Space>
                <Typography.Text type="secondary">语义模型</Typography.Text>
                <Tag color={session.data.model.status === "ready" ? "green" : "orange"}>
                  {MODEL_LABELS[session.data.model.status] ?? session.data.model.status}
                </Tag>
              </Space>
            </Space>
          </Card>
        )}
      </Layout.Content>
    </Layout>
  );
}