import { useEffect, useRef, useState } from "react";

import { buildApiUrl } from "../../../../shared/api";
import {
  preferredSpineAnimation,
  spineFileUrls,
  stopSpinePlayer,
} from "../../../../shared/spine";
import type { AssetCard, AssetMeta } from "../../../../shared/types";

interface HoverPreviewProps {
  card: AssetCard;
  onReady: () => void;
}

function ApngHoverPreview({ card, onReady }: HoverPreviewProps) {
  const [ready, setReady] = useState(false);
  const engine = window.assetfinder.engine;
  const previewUrl = buildApiUrl(
    engine.baseUrl,
    `/api/assets/${card.id}/preview`,
    engine.token,
  );

  const handleLoad = () => {
    setReady(true);
    onReady();
  };

  return (
    <div className="hover-preview" data-hover-state={ready ? "ready" : "loading"}>
      <img src={previewUrl} alt="" onLoad={handleLoad} />
    </div>
  );
}

function SpineHoverPreview({ card, onReady }: HoverPreviewProps) {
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
    const meta = card.meta as AssetMeta;
    const animations = (meta.animations ?? []).filter(Boolean);
    const animation = preferredSpineAnimation(animations);
    const premultipliedAlpha = meta.premultiplied_alpha ?? false;
    const config: Record<string, unknown> = {
      atlasUrl: urls.atlasUrl,
      animation,
      showControls: false,
      alpha: true,
      backgroundColor: "#00000000",
      premultipliedAlpha,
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
        onReady();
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
  }, [card.id, onReady]);

  return (
    <div
      id={containerId}
      className="hover-preview hover-spine"
      data-hover-state={ready ? "ready" : "loading"}
    />
  );
}

export function HoverPreview({ card, onReady }: HoverPreviewProps) {
  if (card.kind === "apng") {
    return <ApngHoverPreview card={card} onReady={onReady} />;
  }
  if (card.kind === "spine") {
    return <SpineHoverPreview card={card} onReady={onReady} />;
  }
  return null;
}
