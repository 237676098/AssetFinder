import { Divider, Drawer, Form, Switch, Typography } from "antd";
import { useEffect, useState } from "react";

import type { Settings } from "../../../../shared/types";
import { createApiClient } from "../../shared/apiClient";
import { ModelPanel } from "../models/ModelPanel";
import { VlmPanel } from "../vlm/VlmPanel";

interface Props {
  open: boolean;
  onClose: () => void;
}

export function SettingsDrawer({ open, onClose }: Props) {
  const [settings, setSettings] = useState<Settings | null>(null);
  const client = createApiClient(
    window.assetfinder.engine.baseUrl,
    window.assetfinder.engine.token,
  );

  useEffect(() => {
    if (open) {
      void client.get<Settings>("/api/settings").then(setSettings);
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
    </Drawer>
  );
}