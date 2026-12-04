import { Button, Descriptions, Drawer } from "antd";
import { useEffect, useState } from "react";

import { buildApiUrl } from "../../../shared/api";
import type { AssetDetail } from "../../../shared/types";

interface Props {
  assetId: string | null;
  onClose: () => void;
  onSimilar: (asset: AssetDetail) => void;
}

export function AssetDetailDrawer({ assetId, onClose, onSimilar }: Props) {
  const [detail, setDetail] = useState<AssetDetail | null>(null);

  useEffect(() => {
    if (!assetId) {
      return;
    }
    void fetch(
      buildApiUrl(
        window.assetfinder.engine.baseUrl,
        `/api/assets/${assetId}`,
        window.assetfinder.engine.token,
      ),
    )
      .then((response) => response.json())
      .then(setDetail);
  }, [assetId]);

  return (
    <Drawer open={detail !== null} onClose={onClose} width={520}>
      {detail && (
        <Descriptions column={1} bordered size="small">
          <Descriptions.Item label="名称">{detail.display_name}</Descriptions.Item>
          <Descriptions.Item label="类型">{detail.kind}</Descriptions.Item>
          <Descriptions.Item label="状态">{detail.status}</Descriptions.Item>
          <Descriptions.Item label="路径">{detail.primary_path}</Descriptions.Item>
          <Descriptions.Item label="操作">
            <Button onClick={() => onSimilar(detail)}>搜相似</Button>
            <Button onClick={() => window.assetfinder.revealPath(detail.primary_path)}>
              定位
            </Button>
          </Descriptions.Item>
        </Descriptions>
      )}
    </Drawer>
  );
}
