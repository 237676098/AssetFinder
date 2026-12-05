import { Alert, Flex, Select, Typography } from "antd";
import { useEffect, useRef, useState } from "react";

import type { AssetDetail, AssetMeta } from "../../../shared/types";

interface Props {
  asset: AssetDetail;
}

export function SpinePlayer({ asset }: Props) {
  const meta = asset.meta as AssetMeta;
  const animations = (meta.animations ?? []).filter(Boolean);
  const [animation, setAnimation] = useState(animations[0] ?? "");
  const [error, setError] = useState<string | null>(null);
  const playerRef = useRef<SpinePlayerLike | null>(null);
  const containerId = `spine-player-${asset.id}`;

  useEffect(() => {
    const first = animations[0] ?? "";
    setAnimation(first);
    const container = document.getElementById(containerId);
    if (!container) {
      return;
    }
    if (!window.spine) {
      setError("Spine 播放器脚本未加载");
      return;
    }
    container.innerHTML = "";
    const engine = window.assetfinder.engine;
    const base = `${engine.baseUrl}/api/assets/${asset.id}/spine/${engine.token}`;
    const isBinary = asset.primary_path.toLowerCase().endsWith(".skel");
    const config: Record<string, unknown> = {
      atlasUrl: `${base}/atlas`,
      animation: first || undefined,
      showControls: false,
      alpha: true,
      backgroundColor: "#00000000",
      viewport: { x: 0, y: 0, width: 480, height: 360, animations: {} },
      success: (player: SpinePlayerLike) => {
        playerRef.current = player;
        if (first) {
          player.setAnimation(first, true);
        }
        player.play();
        setError(null);
      },
      error: (_player: SpinePlayerLike, message: string) => setError(String(message)),
    };
    config[isBinary ? "skelUrl" : "jsonUrl"] = `${base}/skeleton`;
    new window.spine.SpinePlayer(containerId, config);
    return () => {
      container.innerHTML = "";
      playerRef.current = null;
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
