import { useEffect, useRef } from "react";

import { buildSseUrl } from "../../../shared/api";

export function useEventStream(
  onEvent: (event: MessageEvent) => void,
): void {
  const callback = useRef(onEvent);
  callback.current = onEvent;

  useEffect(() => {
    const engine = window.assetfinder.engine;
    const source = new EventSource(buildSseUrl(engine.baseUrl, engine.token));
    source.onmessage = (event) => callback.current(event);
    return () => source.close();
  }, []);
}