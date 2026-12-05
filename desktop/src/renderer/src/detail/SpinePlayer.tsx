import { Alert, Flex, Select, Typography } from "antd";
import { useEffect, useRef, useState } from "react";

import {
  preferredSpineAnimation,
  spineFileUrls,
  stopSpinePlayer,
} from "../../../shared/spine";
import type { AssetDetail, AssetMeta } from "../../../shared/types";

interface Props {
  asset: AssetDetail;
}

export function SpinePlayer({ asset }: Props) {
  const meta = asset.meta as AssetMeta;
  const animations = (meta.animations ?? []).filter(Boolean);
  const [animation, setAnimation] = useState(preferredSpineAnimation(animations) ?? "");
  const [error, setError] = useState<string | null>(null);
  const playerRef = useRef<SpinePlayerLike | null>(null);
  const containerId = `spine-player-${asset.id}`;

  useEffect(() => {
    const first = preferredSpineAnimation(animations) ?? "";
    setAnimation(first);
    const container = document.getElementById(containerId);
    if (!container) {
      return;
    }
    if (!window.spine) {
      setError("Spine 播放器脚本未加载");
      return;
    }
    let cancelled = false;
    container.innerHTML = "";
    const urls = spineFileUrls(window.assetfinder.engine, asset);
    const config: Record<string, unknown> = {
      atlasUrl: urls.atlasUrl,
      animation: first || undefined,
      showControls: false,
      alpha: true,
      backgroundColor: "#00000000",
      viewport: { x: 0, y: 0, width: 480, height: 360, animations: {} },
      success: (player: SpinePlayerLike) => {
        if (cancelled) {
          stopSpinePlayer(player);
          return;
        }
        playerRef.current = player;
        if (first) {
          player.setAnimation(first, true);
        }
        player.play();
        setError(null);
      },
      error: (_player: SpinePlayerLike, message: string) => {
        if (!cancelled) {
          setError(String(message));
        }
      },
    };
    config[urls.isBinary ? "skelUrl" : "jsonUrl"] = urls.skeletonUrl;
    new window.spine.SpinePlayer(containerId, config);
    return () => {
      cancelled = true;
      stopSpinePlayer(playerRef.current);
      playerRef.current = null;
      container.innerHTML = "";
    };
  }, [asset.id]);

  const changeAnimation = (value: string) => {
    setAnimation(value);
    playerRef.current?.setAnimation(value, true);
    playerRef.current?.play();
  };

  return (
    <Flex vertical gap={8}>
      <Flex justify="space-between" align="center">
        <Typography.Text type="secondary">Spine 动画</Typography.Text>
        {animations.length > 1 ? (
          <Select
            size="small"
            value={animation}
            onChange={changeAnimation}
            options={animations.map((name) => ({ label: name, value: name }))}
          />
        ) : (
          <Typography.Text>{animation || "无动画"}</Typography.Text>
        )}
      </Flex>
      <div
        id={containerId}
        style={{ width: 480, height: 360, maxWidth: "100%" }}
      />
      {error ? <Alert type="warning" message={error} /> : null}
    </Flex>
  );
}
