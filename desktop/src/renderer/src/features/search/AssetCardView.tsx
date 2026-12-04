import { Card, Tag } from "antd";

import { buildApiUrl } from "../../../../shared/api";
import type { AssetCard } from "../../../../shared/types";

interface Props {
  card: AssetCard;
  onSelect: (assetId: string) => void;
}

export function AssetCardView({ card, onSelect }: Props) {
  const thumbUrl = card.thumb_url
    ? buildApiUrl(
        window.assetfinder.engine.baseUrl,
        card.thumb_url,
        window.assetfinder.engine.token,
      )
    : undefined;

  return (
    <Card
      hoverable
      size="small"
      onClick={() => onSelect(card.id)}
      cover={
        thumbUrl ? (
          <img
            src={thumbUrl}
            alt={card.display_name}
            style={{ width: "100%", height: 150, objectFit: "cover" }}
          />
        ) : undefined
      }
    >
      <Card.Meta
        title={card.display_name}
        description={<Tag color="blue">{card.kind.toUpperCase()}</Tag>}
      />
    </Card>
  );
}