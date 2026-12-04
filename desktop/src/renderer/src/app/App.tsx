import { SettingOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Layout, Space, Tag, Typography } from "antd";
import { useState } from "react";

import { buildApiUrl } from "../../../shared/api";
import type { SessionInfo } from "../../../shared/types";
import { SettingsDrawer } from "../features/settings/SettingsDrawer";
import { StatusBar } from "../features/status/StatusBar";
import { WorkspacePanel } from "../features/workspaces/WorkspacePanel";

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
  const [settingsOpen, setSettingsOpen] = useState(false);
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
      <Layout.Header
        style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}
      >
        <Space size={16}>
          <Typography.Title level={4} style={{ margin: 0 }}>
            AssetFinder
          </Typography.Title>
          <Typography.Text type="secondary">本地多模态素材检索</Typography.Text>
        </Space>
        <Space>
          {session.data ? (
            <Tag color={session.data.model.status === "ready" ? "green" : "orange"}>
              模型：{MODEL_LABELS[session.data.model.status] ?? session.data.model.status}
            </Tag>
          ) : null}
          <Button icon={<SettingOutlined />} onClick={() => setSettingsOpen(true)}>
            设置
          </Button>
        </Space>
      </Layout.Header>
      <Layout>
        <Layout.Sider width={240} theme="light" style={{ padding: 16 }}>
          <WorkspacePanel />
        </Layout.Sider>
        <Layout.Content style={{ padding: 24 }}>
          {session.isPending ? (
            <Typography.Text type="secondary">正在连接本地引擎…</Typography.Text>
          ) : session.isError ? (
            <Alert
              type="error"
              showIcon
              message="无法连接本地引擎"
              description={session.error.message}
            />
          ) : (
            <Space direction="vertical" size={12}>
              <Typography.Title level={5} style={{ margin: 0 }}>
                素材库
              </Typography.Title>
              <Typography.Text type="secondary">
                在左侧添加或启用目录，随后在此浏览与检索素材。
              </Typography.Text>
            </Space>
          )}
        </Layout.Content>
      </Layout>
      <StatusBar />
      <SettingsDrawer open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </Layout>
  );
}