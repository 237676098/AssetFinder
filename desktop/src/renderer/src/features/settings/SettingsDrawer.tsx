import { Divider, Drawer, Form, Switch, Typography } from "antd";
import { useEffect, useState } from "react";

import type { McpInfo, Settings } from "../../../../shared/types";
import { createApiClient } from "../../shared/apiClient";
import { ModelPanel } from "../models/ModelPanel";
import { VlmPanel } from "../vlm/VlmPanel";

interface Props {
  open: boolean;
  onClose: () => void;
}

export function SettingsDrawer({ open, onClose }: Props) {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [mcpInfo, setMcpInfo] = useState<McpInfo | null>(null);
  const client = createApiClient(
    window.assetfinder.engine.baseUrl,
    window.assetfinder.engine.token,
  );

  useEffect(() => {
    if (open) {
      void client.get<Settings>("/api/settings").then(setSettings);
      void window.assetfinder.mcpInfo().then(setMcpInfo);
    }
  }, [open]);

  const update = async (patch: Partial<Settings>) => {
    const next = await client.patch<Settings>("/api/settings", patch);
    if (next) {
      setSettings(next);
    }
  };

  return (
    <Drawer title="设置" open={open} onClose={onClose} width={420}>
      <Form layout="vertical">
        <Form.Item label="实时监听">
          <Switch
            checked={settings?.watch_enabled ?? true}
            onChange={(value) => void update({ watch_enabled: value })}
          />
        </Form.Item>
        <Form.Item label="启动时增量扫描">
          <Switch
            checked={settings?.auto_scan_on_start ?? true}
            onChange={(value) => void update({ auto_scan_on_start: value })}
          />
        </Form.Item>
        <Typography.Text type="secondary">
          排除规则可在素材库目录中设置。
        </Typography.Text>
      </Form>
      <Divider />
      <Typography.Title level={5}>语义模型</Typography.Title>
      <ModelPanel />
      <Divider />
      <Typography.Title level={5}>视觉语义标注（VLM）</Typography.Title>
      <VlmPanel />
      <Divider />
      <Typography.Title level={5}>MCP 集成</Typography.Title>
      <Typography.Paragraph type="secondary">
        AssetFinder 运行期间（可隐藏到托盘），Codex CLI / Claude Code
        可通过以下配置调用只读工具 search_assets。退出应用后工具不可用。
      </Typography.Paragraph>
      <Typography.Text strong>Claude Code</Typography.Text>
      <Typography.Paragraph
        code
        copyable={{ text: mcpInfo?.claudeCodeCommand ?? "" }}
        style={{ whiteSpace: "pre-wrap", wordBreak: "break-all" }}
      >
        {mcpInfo?.claudeCodeCommand ?? "加载中…"}
      </Typography.Paragraph>
      <Typography.Text strong>Codex（~/.codex/config.toml）</Typography.Text>
      <Typography.Paragraph
        code
        copyable={{ text: mcpInfo?.codexConfig ?? "" }}
        style={{ whiteSpace: "pre-wrap", wordBreak: "break-all" }}
      >
        {mcpInfo?.codexConfig ?? "加载中…"}
      </Typography.Paragraph>
    </Drawer>
  );
}