import { SettingOutlined } from "@ant-design/icons";
import { Alert, Button, Layout, Space, Tag, Typography, message } from "antd";
import { useEffect, useState } from "react";

import { buildApiUrl } from "../../../shared/api";
import { useDebouncedValue } from "../shared/useDebouncedValue";
import { useSearch } from "../features/search/useSearch";
import type { SearchKind } from "../shared/searchParams";
import { SearchBar } from "../features/search/SearchBar";
import { FilterBar } from "../features/search/FilterBar";
import { ResultGrid } from "../features/search/ResultGrid";
import { AssetDetailDrawer } from "../detail/AssetDetailDrawer";
import { ModelBanner } from "../features/models/ModelBanner";
import { useModelStatus } from "../features/models/useModelStatus";
import { SettingsDrawer } from "../features/settings/SettingsDrawer";
import { StatusBar } from "../features/status/StatusBar";
import { WorkspacePanel } from "../features/workspaces/WorkspacePanel";
import type { Workspace } from "../../../shared/types";

export function App() {
  const engine = window.assetfinder.engine;
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<SearchKind>("all");
  const [workspaceId, setWorkspaceId] = useState<string | null>(null);
  const [onlyReady, setOnlyReady] = useState(false);
  const [imageQueryId, setImageQueryId] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const models = useModelStatus();
  const model = models[0];

  const debounced = useDebouncedValue(query, 250);
  const search = useSearch(
    { query: debounced, imageQueryId, weights: "image", kind, workspaceId, onlyReady },
    null,
  );

  useEffect(() => {
    void fetch(buildApiUrl(engine.baseUrl, "/api/workspaces", engine.token))
      .then((response) => response.json())
      .then(setWorkspaces);
  }, []);

  const onPickImage = async () => {
    const file = await window.assetfinder.pickImage();
    if (!file) {
      return;
    }
    const form = new FormData();
    form.append("file", new File([file.data], file.name));
    const response = await fetch(buildApiUrl(engine.baseUrl, "/api/search/image", engine.token), {
      method: "POST",
      body: form,
      headers: { "X-AssetFinder-Token": engine.token },
    });
    if (!response.ok) {
      message.error("以图搜图失败");
      return;
    }
    const data = await response.json();
    setImageQueryId(data.image_query_id);
  };

  const downloadModel = async () => {
    if (!model) {
      return;
    }
    await fetch(`${engine.baseUrl}/api/models/${model.id}/download`, {
      method: "POST",
      headers: { "X-AssetFinder-Token": engine.token },
    });
  };

  return (
    <Layout style={{ height: "100%" }}>
      <Layout.Header style={{ display: "flex", alignItems: "center", gap: 16 }}>
        <Typography.Title level={4} style={{ margin: 0, color: "#fff" }}>
          AssetFinder
        </Typography.Title>
        <div style={{ flex: 1 }}>
          <SearchBar
            value={query}
            onChange={setQuery}
            onSubmit={setQuery}
            onPickImage={onPickImage}
            semantic={search.semantic}
            total={search.total}
          />
        </div>
        <Button icon={<SettingOutlined />} onClick={() => setSettingsOpen(true)} />
      </Layout.Header>
      <Layout>
        <Layout.Sider width={280} theme="light" style={{ padding: 12 }}>
          <Space direction="vertical" size={16} style={{ width: "100%" }}>
            <FilterBar
              kind={kind}
              onKindChange={setKind}
              workspaceId={workspaceId}
              onWorkspaceChange={setWorkspaceId}
              onlyReady={onlyReady}
              onOnlyReadyChange={setOnlyReady}
              workspaces={workspaces}
            />
            <WorkspacePanel />
          </Space>
        </Layout.Sider>
        <Layout.Content style={{ padding: 16 }}>
          {model ? (
            <ModelBanner state={model.state} onDownload={() => void downloadModel()} />
          ) : null}
          {search.error ? (
            <Alert type="error" message={search.error.message} />
          ) : (
            <ResultGrid
              items={search.items}
              onSelect={setSelectedId}
              hasNextPage={search.hasNextPage}
              fetchNextPage={search.fetchNextPage}
              isLoading={search.isLoading}
            />
          )}
        </Layout.Content>
      </Layout>
      <StatusBar />
      <AssetDetailDrawer
        assetId={selectedId}
        onClose={() => setSelectedId(null)}
        onSimilar={(detail) => setImageQueryId(detail.id)}
      />
      <SettingsDrawer open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </Layout>
  );
}
