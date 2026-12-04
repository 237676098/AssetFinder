import type { IndexStatus } from "../../../shared/types";

export function mergeIndexStatus(
  prev: IndexStatus,
  event: { type: string; data: Partial<IndexStatus> },
): IndexStatus {
  if (event.type === "index_progress") {
    return {
      ...prev,
      done: event.data.done ?? prev.done,
      total: event.data.total ?? prev.total,
    };
  }
  return prev;
}