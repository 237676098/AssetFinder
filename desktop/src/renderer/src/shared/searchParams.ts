export type SearchKind = "all" | "image" | "apng" | "spine";

export interface SearchState {
  query: string;
  imageQueryId: string | null;
  weights: "image" | "balanced";
  kind: SearchKind;
  workspaceId: string | null;
  onlyReady: boolean;
}

export interface SearchBody {
  query?: string;
  image_query_id?: string;
  weights?: "image" | "balanced";
  filters: {
    kind: SearchKind;
    workspace_id?: string;
    only_ready: boolean;
  };
  limit: number;
  offset: number;
}

export function buildSearchBody(state: SearchState, offset = 0): SearchBody {
  const filters: SearchBody["filters"] = {
    kind: state.kind,
    only_ready: state.onlyReady,
  };
  if (state.workspaceId) {
    filters.workspace_id = state.workspaceId;
  }

  const body: SearchBody = { filters, limit: 100, offset };
  const query = state.query.trim();
  if (query) {
    body.query = query;
  }
  if (state.imageQueryId) {
    body.image_query_id = state.imageQueryId;
    body.weights = state.weights;
  }
  return body;
}