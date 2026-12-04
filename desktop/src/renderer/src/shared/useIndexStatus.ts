import { useState } from "react";

import { mergeIndexStatus } from "./status";
import type { IndexStatus } from "../../../shared/types";
import { useEventStream } from "./useEventStream";

export function useIndexStatus(): IndexStatus {
  const [status, setStatus] = useState<IndexStatus>({
    running: false,
    paused: false,
    workspace_id: null,
    done: 0,
    total: 0,
  });

  useEventStream((event) => {
    const data = JSON.parse(event.data);
    setStatus((prev) => mergeIndexStatus(prev, data));
  });

  return status;
}