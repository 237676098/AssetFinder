import { Card, Tag } from "antd";
import { useEffect, useState } from "react";

import { buildApiUrl } from "../../../../shared/api";
import type { AssetCard } from "../../../../shared/types";
import { HoverPreview } from "./HoverPreview";

const HOVER_DELAY_MS = 300;

interface Props {
  card: AssetCard;
  onSelect: (assetId: string) => void;
}

export function AssetCardView({ card, onSelect }: Props) {
  const [hovered, setHovered] = useState(false);
  const [previewActive, setPreviewActive] = useState(false);
  const animatable =
    (card.kind === "apng" || card.kind === "spine") && card.status === "ready";
  const thumbUrl = card.thumb_url
    ? buildApiUrl(
        window.assetfinder.engine.baseUrl,
        card.thumb_url,
        window.assetfinder.engine.token,
      )
    : undefined;

  useEffect(() => {
    if (!hovered || !animatable) {
      setPreviewActive(false);
      return;
    }
    const timer = window.setTimeout(() => setPreviewActive(true), HOVER_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [hovered, animatable, card.id]);

  return (
    <div
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <Card
        hoverable
        size="small"
        onClick={() => onSelect(card.id)}
        cover={
          <div className="asset-cover">
            {thumbUrl ? <img src={thumbUrl} alt={card.display_name} /> : null}
            {previewActive ? <HoverPreview card={card} /> : null}
          </div>
        }
      >
        <Card.Meta
          title={card.display_name}
          description={<Tag color="blue">{card.kind.toUpperCase()}</Tag>}
        />
      </Card>
    </div>
  );
}
