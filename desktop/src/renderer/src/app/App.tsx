import { SettingOutlined } from "@ant-design/icons";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Layout, Space, Tag, Typography, message } from "antd";
import { useEffect, useState } from "react";

import { buildApiUrl } from "../../../shared/api";
import type { SearchKind } from "../shared/searchParams";
import { useDebouncedValue } from "../shared/useDebouncedValue";
import { AssetDetailDrawer } from "../detail/AssetDetailDrawer";
import { ActivityDrawer } from "../features/activity/ActivityDrawer";
import { ActivityIndicator } from "../features/activity/ActivityIndicator";
import { useActivity } from "../features/activity/ActivityProvider";
import { FilterBar } from "../features/search/FilterBar";
import { ImageQueryChip } from "../features/search/ImageQueryChip";
import { ResultGrid } from "../features/search/ResultGrid";
import { SearchBar } from "../features/search/SearchBar";
import { useSearch } from "../features/search/useSearch";
import { ModelBanner } from "../features/models/ModelBanner";
import { useModelStatus } from "../features/models/useModelStatus";
import { SettingsDrawer } from "../features/settings/SettingsDrawer";
import { StatusBar } from "../features/status/StatusBar";
import { WorkspacePanel } from "../features/workspaces/WorkspacePanel";
import type { Workspace } from "../../../shared/types";

export function App() {
  const engine = window.assetfinder.engine;
  const queryClient = useQueryClient();
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<SearchKind>("all");
  const [workspaceId, setWorkspaceId] = useState<string | null>(null);
  const [onlyReady, setOnlyReady] = useState(false);
  const [imageQuery, setImageQuery] = useState<{ id: string; thumbUrl: string } | null>(null);
  const [weights, setWeights] = useState<"image" | "balanced">("image");
  const [similarAssetId, setSimilarAssetId] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [activityOpen, setActivityOpen] = useState(false);
  const [pasting, setPasting] = useState(false);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const { activity, dataVersion, runAction } = useActivity();
  const models = useModelStatus();
  const model = models[0];

  const debounced = useDebouncedValue(query, 250);
  const search = useSearch(
    {
      query: debounced,
      imageQueryId: imageQuery?.id ?? null,
      weights,
      kind,
      workspaceId,
      onlyReady,
    },
    similarAssetId,
  );

  useEffect(() => {
    void queryClient.invalidateQueries({ queryKey: ["search"] });
  }, [dataVersion, queryClient]);

  useEffect(() => {
    void fetch(buildApiUrl(engine.baseUrl, "/api/workspaces", engine.token))
      .then((response) => response.json())
      .then(setWorkspaces);
  }, [dataVersion]);

  const onPasteImage = async (file: File) => {
    if (pasting) {
      return;
    }
    setPasting(true);
    try {
      const form = new FormData();
      form.append("file", file, file.name || "clipboard.png");
      const response = await fetch(
        buildApiUrl(engine.baseUrl, "/api/search/image", engine.token),
        {
          method: "POST",
          body: form,
          headers: { "X-AssetFinder-Token": engine.token },
        },
      );
      if (!response.ok) {
        message.error("以图搜图失败");
        return;
      }
      const data = await response.json();
      setImageQuery({ id: data.image_query_id, thumbUrl: data.thumb_url });
      setSimilarAssetId(null);
    } catch {
      message.error("以图搜图失败");
    } finally {
      setPasting(false);
    }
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
      <Layout.Header
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
        }}
      >
        <Space size={16}>
          <Typography.Title level={4} style={{ margin: 0, color: "#fff" }}>
            AssetFinder
          </Typography.Title>
          <Typography.Text style={{ color: "rgba(255,255,255,0.65)" }}>
            本地多模态素材检索
          </Typography.Text>
        </Space>
        <Space>
          <ActivityIndicator
            activity={activity}
            onOpen={() => setActivityOpen(true)}
          />
          {model ? (
            <Tag color={model.state === "ready" ? "green" : "orange"}>
              模型：{model.state === "ready" ? "已就绪" : "未就绪"}
            </Tag>
          ) : null}
          <Button icon={<SettingOutlined />} onClick={() => setSettingsOpen(true)} />
        </Space>
      </Layout.Header>
      <Layout>
        <Layout.Sider width={280} theme="light" style={{ padding: 12 }}>
          <Space direction="vertical" size={16} style={{ width: "100%" }}>
            <WorkspacePanel refreshToken={dataVersion} />
          </Space>
        </Layout.Sider>
        <Layout.Content
          style={{ padding: 16, display: "flex", flexDirection: "column", gap: 12, minWidth: 0 }}
        >
          <SearchBar
            value={query}
            onChange={(value) => {
              setQuery(value);
              setSimilarAssetId(null);
            }}
            onSubmit={setQuery}
            onPasteImage={(file) => void onPasteImage(file)}
            semantic={search.semantic}
            total={search.total}
            searching={search.isFetching}
            pasting={pasting}
          />
          <FilterBar
            kind={kind}
            onKindChange={setKind}
            workspaceId={workspaceId}
            onWorkspaceChange={setWorkspaceId}
            onlyReady={onlyReady}
            onOnlyReadyChange={setOnlyReady}
            workspaces={workspaces}
          />
          {imageQuery ? (
            <ImageQueryChip
              thumbUrl={buildApiUrl(engine.baseUrl, imageQuery.thumbUrl, engine.token)}
              hasText={debounced.trim().length > 0}
              weights={weights}
              onWeightsChange={setWeights}
              onClear={() => setImageQuery(null)}
            />
          ) : null}
          {similarAssetId ? (
            <Tag closable onClose={() => setSimilarAssetId(null)} color="purple">
              正在查看相似素材
            </Tag>
          ) : null}
          {model && !activity.active.some((task) => task.kind === "model_prepare") ? (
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
      <StatusBar activity={activity} onOpen={() => setActivityOpen(true)} />
      <AssetDetailDrawer
        assetId={selectedId}
        onClose={() => setSelectedId(null)}
        onSimilar={(detail) => {
          setSimilarAssetId(detail.id);
          setSelectedId(null);
        }}
      />
      <SettingsDrawer open={settingsOpen} onClose={() => setSettingsOpen(false)} />
      <ActivityDrawer
        open={activityOpen}
        onClose={() => setActivityOpen(false)}
        activity={activity}
        onAction={runAction}
      />
    </Layout>
  );
}
