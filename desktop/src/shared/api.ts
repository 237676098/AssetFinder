export interface EngineInfo {
  baseUrl: string;
  token: string;
}

export type QueryParamValue = string | number | null | undefined;

export function buildApiUrl(
  baseUrl: string,
  path: string,
  token: string,
  params: Record<string, QueryParamValue> = {},
): string {
  const search = new URLSearchParams();
  search.set("token", token);
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null) {
      search.set(key, String(value));
    }
  }
  return `${baseUrl}${path}?${search.toString()}`;
}

export function buildSseUrl(baseUrl: string, token: string): string {
  return buildApiUrl(baseUrl, "/api/events", token);
}