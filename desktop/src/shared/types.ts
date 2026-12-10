export type AssetKind = "image" | "apng" | "spine";
export type AssetStatus = "ready" | "incomplete" | "error";

export interface ModelStatus {
  status: string;
  downloaded: number;
  total: number;
  speed: number;
  error: string | null;
}

export interface SessionInfo {
  version: string;
  model: ModelStatus;
  semantic_ready: boolean;
}

export interface Workspace {
  id: string;
  path: string;
  name: string;
  enabled: boolean;
  exclude_globs: string[];
  created_at: number;
  last_scan_at: number | null;
}

export interface WorkspaceStats {
  asset_count: number;
  incomplete_count: number;
}

export interface AssetCard {
  id: string;
  workspace_id: string;
  kind: AssetKind;
  display_name: string;
  primary_path: string;
  status: AssetStatus;
  width: number | null;
  height: number | null;
  meta: Record<string, unknown>;
  caption: string;
  score: number | null;
  thumb_url: string | null;
}

export interface AssetDetail extends AssetCard {
  related_paths: string[];
  size_bytes: number | null;
  mtime: number | null;
  embedding_version: string | null;
  indexed_at: number;
  error: string | null;
  preview_url: string | null;
}

export interface AssetMeta {
  version?: string | null;
  animations?: string[];
  skins?: string[];
  slots?: string[];
  frames?: number;
  duration_ms?: number;
  loops?: number;
  premultiplied_alpha?: boolean | null;
  vlm?: {
    caption_zh?: string;
    subject?: string;
    placement?: string[];
    category?: string[];
    tags?: string[];
    confidence?: number;
  };
  incomplete_reasons?: string[];
}

export interface SearchFilters {
  kind: "all" | AssetKind;
  workspace_id: string | null;
  only_ready: boolean;
}

export interface SearchBody {
  query?: string;
  image_query_id?: string;
  weights?: "image" | "balanced";
  filters: SearchFilters;
  limit: number;
  offset: number;
}

export interface SearchPage {
  items: AssetCard[];
  total: number;
  offset: number;
  limit: number;
  semantic: boolean;
}

export interface IndexStatus {
  running: boolean;
  paused: boolean;
  workspace_id: string | null;
  done: number;
  total: number;
}

export interface ModelInfo {
  id: string;
  name: string;
  version: string;
  size: number;
  state: string;
  downloaded: number;
  total: number;
  speed: number;
  error: string | null;
}

export interface VlmInfo {
  id: string;
  name: string;
  version: string;
  size: number;
  state: string;
  downloaded: number;
  total: number;
  speed: number;
  error: string | null;
  runtime: string;
  port: number | null;
  annotating: boolean;
  paused: boolean;
  done: number;
  annotate_total: number;
  annotate_error: string | null;
}

export interface Settings {
  watch_enabled: boolean;
  auto_scan_on_start: boolean;
}

export interface McpInfo {
  nodePath: string;
  serverPath: string;
  runtimeFile: string;
  claudeCodeCommand: string;
  codexConfig: string;
}