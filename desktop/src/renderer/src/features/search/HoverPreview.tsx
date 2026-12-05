import { useEffect, useRef, useState } from "react";

import { buildApiUrl } from "../../../../shared/api";
import {
  preferredSpineAnimation,
  spineFileUrls,
  stopSpinePlayer,
} from "../../../../shared/spine";
import type { AssetCard, AssetMeta } from "../../../../shared/types";

export const HOVER_PREVIEW_HEIGHT = 150;

function ApngHoverPreview({ card }: { card: AssetCard }) {
  const [ready, setReady] = useState(false);
  const engine = window.assetfinder.engine;
  const previewUrl = buildApiUrl(
    engine.baseUrl,
    `/api/assets/${card.id}/preview`,
    engine.token,
  );

  return (
    <div className="hover-preview" data-hover-state={ready ? "ready" : "loading"}>
      <img src={previewUrl} alt="" onLoad={() => setReady(true)} />
    </div>
  );
}

function SpineHoverPreview({ card }: { card: AssetCard }) {
  const [ready, setReady] = useState(false);
  const playerRef = useRef<SpinePlayerLike | null>(null);
  const containerId = `hover-spine-${card.id}`;

  useEffect(() => {
    const container = document.getElementById(containerId);
    if (!container || !window.spine) {
      return;
    }
    let cancelled = false;
    const engine = window.assetfinder.engine;
    const urls = spineFileUrls(engine, card);
    const animations = ((card.meta as AssetMeta).animations ?? []).filter(Boolean);
    const animation = preferredSpineAnimation(animations);
    const config: Record<string, unknown> = {
      atlasUrl: urls.atlasUrl,
      animation,
      showControls: false,
      alpha: true,
      backgroundColor: "#00000000",
      viewport: {
        x: 0,
        y: 0,
        width: Math.max(container.clientWidth, 1),
        height: HOVER_PREVIEW_HEIGHT,
        animations: {},
      },
      success: (player: SpinePlayerLike) => {
        if (cancelled) {
          stopSpinePlayer(player);
          return;
        }
        playerRef.current = player;
        if (animation) {
          player.setAnimation(animation, true);
        }
        player.play();
        setReady(true);
      },
      error: () => {
        if (!cancelled) {
          setReady(false);
        }
      },
    };
    config[urls.isBinary ? "skelUrl" : "jsonUrl"] = urls.skeletonUrl;

    try {
      new window.spine.SpinePlayer(containerId, config);
    } catch {
      setReady(false);
    }

    return () => {
      cancelled = true;
      stopSpinePlayer(playerRef.current);
      playerRef.current = null;
      container.innerHTML = "";
    };
  }, [card.id]);

  return (
    <div
      id={containerId}
      className="hover-preview hover-spine"
      data-hover-state={ready ? "ready" : "loading"}
    />
  );
}

export function HoverPreview({ card }: { card: AssetCard }) {
  if (card.kind === "apng") {
    return <ApngHoverPreview card={card} />;
  }
  if (card.kind === "spine") {
    return <SpineHoverPreview card={card} />;
  }
  return null;
}
