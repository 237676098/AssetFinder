import { useEffect, useState } from "react";

import { buildApiUrl } from "../../../../shared/api";
import type { ModelInfo } from "../../../../shared/types";

export function useModelStatus(): ModelInfo[] {
  const [models, setModels] = useState<ModelInfo[]>([]);

  useEffect(() => {
    const load = () => {
      void fetch(
        buildApiUrl(
          window.assetfinder.engine.baseUrl,
          "/api/models",
          window.assetfinder.engine.token,
        ),
      )
        .then((response) => response.json())
        .then((data: { models?: ModelInfo[] }) => setModels(data.models ?? []))
        .catch(() => setModels([]));
    };
    load();
    const timer = window.setInterval(load, 2000);
    return () => window.clearInterval(timer);
  }, []);

  return models;
}