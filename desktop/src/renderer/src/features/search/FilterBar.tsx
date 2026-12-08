import { Segmented, Select, Space, Switch, Typography } from "antd";

import type { Workspace } from "../../../../shared/types";
import type { SearchKind } from "../../shared/searchParams";

interface Props {
  kind: SearchKind;
  onKindChange: (kind: SearchKind) => void;
  workspaceId: string | null;
  onWorkspaceChange: (workspaceId: string | null) => void;
  onlyReady: boolean;
  onOnlyReadyChange: (onlyReady: boolean) => void;
  workspaces: Workspace[];
}

const KIND_OPTIONS = [
  { label: "全部", value: "all" },
  { label: "图片", value: "image" },
  { label: "APNG", value: "apng" },
  { label: "Spine", value: "spine" },
];

export function FilterBar({
  kind,
  onKindChange,
  workspaceId,
  onWorkspaceChange,
  onlyReady,
  onOnlyReadyChange,
  workspaces,
}: Props) {
  return (
    <Space wrap size={12} align="center">
      <Typography.Text type="secondary">结果筛选</Typography.Text>
      <Segmented
        options={KIND_OPTIONS}
        value={kind}
        onChange={(value) => onKindChange(value as SearchKind)}
      />
      <Select
        allowClear
        placeholder="全部目录"
        style={{ width: 200 }}
        value={workspaceId ?? undefined}
        onChange={(value) => onWorkspaceChange(value ?? null)}
        options={workspaces.map((workspace) => ({
          label: workspace.name,
          value: workspace.id,
        }))}
      />
      <Space size={6}>
        <Typography.Text type="secondary">仅可用</Typography.Text>
        <Switch size="small" checked={onlyReady} onChange={onOnlyReadyChange} />
      </Space>
    </Space>
  );
}