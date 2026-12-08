import { Button, Descriptions, Drawer, Flex, Tag, Typography } from "antd";
import { useEffect, useState } from "react";

import { buildApiUrl } from "../../../shared/api";
import type { AssetDetail, AssetMeta } from "../../../shared/types";
import { SpinePlayer } from "./SpinePlayer";

interface Props {
  assetId: string | null;
  onClose: () => void;
  onSimilar: (asset: AssetDetail) => void;
}

export function AssetDetailDrawer({ assetId, onClose, onSimilar }: Props) {
  const [detail, setDetail] = useState<AssetDetail | null>(null);
  const engine = window.assetfinder.engine;

  useEffect(() => {
    if (!assetId) {
      setDetail(null);
      return;
    }
    void fetch(
      buildApiUrl(engine.baseUrl, `/api/assets/${assetId}`, engine.token),
    )
      .then((response) => response.json())
      .then(setDetail);
  }, [assetId]);

  const previewUrl = detail?.preview_url
    ? buildApiUrl(engine.baseUrl, detail.preview_url, engine.token)
    : null;
  const meta = (detail?.meta ?? {}) as AssetMeta;

  return (
    <Drawer open={detail !== null} onClose={onClose} width={560}>
      {detail && (
        <Flex vertical gap={16}>
          {detail.kind === "spine" ? (
            <SpinePlayer key={detail.id} asset={detail} />
          ) : previewUrl ? (
            <img
              src={previewUrl}
              alt={detail.display_name}
              style={{
                width: "100%",
                maxHeight: 360,
                objectFit: "contain",
                background: "rgba(0,0,0,0.04)",
                borderRadius: 8,
              }}
            />
          ) : null}

          {meta.animations?.length ? (
            <Flex gap={4} wrap>
              <Typography.Text type="secondary">动画：</Typography.Text>
              {meta.animations.map((name) => (
                <Tag key={name}>{name}</Tag>
              ))}
            </Flex>
          ) : null}

          {meta.vlm?.caption_zh ? (
            <Flex vertical gap={6}>
              <Typography.Text type="secondary">语义描述</Typography.Text>
              <Typography.Paragraph style={{ marginBottom: 4 }}>
                {meta.vlm.caption_zh}
              </Typography.Paragraph>
              <Flex gap={4} wrap>
                {(meta.vlm.tags ?? []).slice(0, 12).map((name) => (
                  <Tag key={name}>{name}</Tag>
                ))}
              </Flex>
            </Flex>
          ) : null}

          <Descriptions column={1} bordered size="small">
            <Descriptions.Item label="名称">{detail.display_name}</Descriptions.Item>
            <Descriptions.Item label="类型">{detail.kind}</Descriptions.Item>
            <Descriptions.Item label="状态">{detail.status}</Descriptions.Item>
            <Descriptions.Item label="路径">{detail.primary_path}</Descriptions.Item>
            <Descriptions.Item label="操作">
              <Flex gap={8}>
                <Button onClick={() => onSimilar(detail)}>搜相似</Button>
                <Button onClick={() => window.assetfinder.revealPath(detail.primary_path)}>
                  定位
                </Button>
              </Flex>
            </Descriptions.Item>
          </Descriptions>
        </Flex>
      )}
    </Drawer>
  );
}