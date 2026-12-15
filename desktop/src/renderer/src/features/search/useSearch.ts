import { useInfiniteQuery } from "@tanstack/react-query";

import { buildApiUrl } from "../../../../shared/api";
import type { SearchPage } from "../../../../shared/types";
import { buildSearchBody, type SearchState } from "../../shared/searchParams";

export interface SearchResult {
  items: SearchPage["items"];
  total: number;
  semantic: boolean;
  isLoading: boolean;
  isFetching: boolean;
  isFetchingNextPage: boolean;
  hasNextPage: boolean;
  fetchNextPage: () => void;
  error: Error | null;
}

async function fetchSearchPage(
  state: SearchState,
  offset: number,
  similarAssetId: string | null,
): Promise<SearchPage> {
  const engine = window.assetfinder.engine;
  if (similarAssetId) {
    const params: Record<string, string | number> = {
      limit: 100,
      offset,
      kind: state.kind,
    };
    if (state.workspaceId) {
      params.workspace_id = state.workspaceId;
    }
    if (state.onlyReady) {
      params.only_ready = "true";
    }
    const response = await fetch(
      buildApiUrl(
        engine.baseUrl,
        `/api/assets/${similarAssetId}/similar`,
        engine.token,
        params,
      ),
    );
    if (!response.ok) {
      throw new Error(await response.text());
    }
    return response.json();
  }

  const response = await fetch(`${engine.baseUrl}/api/search`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-AssetFinder-Token": engine.token,
    },
    body: JSON.stringify(buildSearchBody(state, offset)),
  });
  if (!response.ok) {
    throw new Error(await response.text());
  }
  return response.json();
}

export function useSearch(state: SearchState, similarAssetId: string | null): SearchResult {
  const query = useInfiniteQuery({
    queryKey: ["search", state, similarAssetId],
    queryFn: ({ pageParam }) =>
      fetchSearchPage(state, pageParam as number, similarAssetId),
    initialPageParam: 0,
    getNextPageParam: (lastPage) =>
      lastPage.offset + lastPage.limit < lastPage.total
        ? lastPage.offset + lastPage.limit
        : undefined,
    staleTime: 10_000,
  });

  const items = query.data?.pages.flatMap((page) => page.items) ?? [];
  return {
    items,
    total: query.data?.pages[0]?.total ?? 0,
    semantic: query.data?.pages[0]?.semantic ?? false,
    isLoading: query.isPending,
    isFetching: query.isFetching,
    isFetchingNextPage: query.isFetchingNextPage,
    hasNextPage: query.hasNextPage,
    fetchNextPage: () => void query.fetchNextPage(),
    error: query.error instanceof Error ? query.error : null,
  };
}