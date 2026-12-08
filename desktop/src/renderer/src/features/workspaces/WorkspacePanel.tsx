import { DeleteOutlined, PlusOutlined, SettingOutlined } from "@ant-design/icons";
import {
  Button,
  Empty,
  Flex,
  List,
  message,
  Modal,
  Space,
  Switch,
  Tag,
  Typography,
} from "antd";
import { useCallback, useEffect, useState } from "react";

import type { Workspace, WorkspaceStats } from "../../../../shared/types";
import { createApiClient } from "../../shared/apiClient";

const client = createApiClient(
  window.assetfinder.engine.baseUrl,
  window.assetfinder.engine.token,
);

interface Props {
  refreshToken?: number;
}

export function WorkspacePanel({ refreshToken = 0 }: Props) {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [stats, setStats] = useState<Record<string, WorkspaceStats>>({});
  const [editing, setEditing] = useState<Workspace | null>(null);
  const [excludeText, setExcludeText] = useState("");

  const refresh = useCallback(async () => {
    const list = await client.get<Workspace[]>("/api/workspaces");
    setWorkspaces(list);
    const counts = await Promise.all(
      list.map((workspace) =>
        client.get<WorkspaceStats>(`/api/workspaces/${workspace.id}/stats`),
      ),
    );
    setStats(
      Object.fromEntries(list.map((workspace, index) => [workspace.id, counts[index]])),
    );
  }, [client]);

  useEffect(() => {
    void refresh();
  }, [refresh, refreshToken]);

  const addWorkspace = async () => {
    const path = await window.assetfinder.pickFolder();
    if (!path) {
      return;
    }
    try {
      await client.post("/api/workspaces", { path });
      await refresh();
    } catch (error) {
      message.error(error instanceof Error ? error.message : "添加目录失败");
    }
  };

  const setEnabled = async (workspace: Workspace, enabled: boolean) => {
    await client.patch(`/api/workspaces/${workspace.id}`, { enabled });
    await refresh();
  };

  const remove = (workspace: Workspace) => {
    Modal.confirm({
      title: `移除「${workspace.name}」？`,
      content: "只会删除索引、缩略图与向量，不会删除源文件。",
      okText: "移除",
      cancelText: "取消",
      async onOk() {
        await client.delete(`/api/workspaces/${workspace.id}`);
        await refresh();
      },
    });
  };

  const saveExcludes = async () => {
    if (!editing) {
      return;
    }
    const globs = excludeText
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
    await client.patch(`/api/workspaces/${editing.id}`, { exclude_globs: globs });
    setEditing(null);
    await refresh();
  };

  const openExcludes = (workspace: Workspace) => {
    setEditing(workspace);
    setExcludeText(workspace.exclude_globs.join("\n"));
  };

  return (
    <Flex vertical gap={12}>
      <Flex justify="space-between" align="center">
        <Typography.Text strong>素材库</Typography.Text>
        <Button size="small" icon={<PlusOutlined />} onClick={() => void addWorkspace()}>
          添加
        </Button>
      </Flex>

      {workspaces.length === 0 ? (
        <Empty description="尚未添加素材目录" image={Empty.PRESENTED_IMAGE_SIMPLE} />
      ) : (
        <List
          size="small"
          dataSource={workspaces}
          renderItem={(workspace) => (
            <List.Item
              key={workspace.id}
              style={{ opacity: workspace.enabled ? 1 : 0.55 }}
              actions={[
                <Button
                  key="excludes"
                  size="small"
                  type="text"
                  icon={<SettingOutlined />}
                  onClick={() => openExcludes(workspace)}
                />,
                <Button
                  key="remove"
                  size="small"
                  type="text"
                  danger
                  icon={<DeleteOutlined />}
                  onClick={() => remove(workspace)}
                />,
              ]}
            >
              <Flex vertical gap={4} style={{ width: "100%" }}>
                <Space>
                  <Switch
                    size="small"
                    checked={workspace.enabled}
                    onChange={(value) => void setEnabled(workspace, value)}
                  />
                  <Typography.Text ellipsis style={{ maxWidth: 130 }}>
                    {workspace.name}
                  </Typography.Text>
                </Space>
                <Space size={4} wrap>
                  <Tag>{stats[workspace.id]?.asset_count ?? 0} 素材</Tag>
                  {stats[workspace.id]?.incomplete_count ? (
                    <Tag color="orange">
                      {stats[workspace.id].incomplete_count} 待检查
                    </Tag>
                  ) : null}
                </Space>
              </Flex>
            </List.Item>
          )}
        />
      )}

      <Modal
        title={`排除规则 · ${editing?.name ?? ""}`}
        open={editing !== null}
        onCancel={() => setEditing(null)}
        onOk={() => void saveExcludes()}
        okText="保存"
        cancelText="取消"
      >
        <Typography.Paragraph type="secondary">
          每行一个通配符，匹配相对路径或文件名；不在支持格式内的文件会自动忽略。
        </Typography.Paragraph>
        <textarea
          value={excludeText}
          onChange={(event) => setExcludeText(event.target.value)}
          rows={8}
          placeholder={"cache/**\nui/**\n*_mask.png\n**/loading/**"}
          style={{ width: "100%", padding: 8, borderRadius: 8, resize: "vertical" }}
        />
      </Modal>
    </Flex>
  );
}