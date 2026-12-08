import { useEffect, useState } from "react";

import { buildApiUrl } from "../../../../shared/api";
import type { VlmInfo } from "../../../../shared/types";

export function useVlmStatus(): VlmInfo | null {
  const [status, setStatus] = useState<VlmInfo | null>(null);

  useEffect(() => {
    const load = () => {
      void fetch(
        buildApiUrl(
          window.assetfinder.engine.baseUrl,
          "/api/vlm/status",
          window.assetfinder.engine.token,
        ),
      )
        .then((response) => response.json())
        .then(setStatus);
    };
    load();
    const timer = window.setInterval(load, 2000);
    return () => window.clearInterval(timer);
  }, []);

  return status;
}