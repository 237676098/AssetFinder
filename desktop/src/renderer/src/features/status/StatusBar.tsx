import { Button, Flex, Progress, Typography } from "antd";

import { createApiClient } from "../../shared/apiClient";
import { useIndexStatus } from "../../shared/useIndexStatus";

export function StatusBar() {
  const status = useIndexStatus();
  const client = createApiClient(
    window.assetfinder.engine.baseUrl,
    window.assetfinder.engine.token,
  );

  const togglePause = () => {
    void client.post(status.paused ? "/api/index/resume" : "/api/index/pause");
  };

  return (
    <Flex
      align="center"
      gap={12}
      style={{ padding: "8px 16px", borderTop: "1px solid rgba(255,255,255,0.08)" }}
    >
      <Typography.Text type="secondary">
        {status.running
          ? `正在索引 ${status.done} / ${status.total}`
          : status.total > 0
            ? `上次索引 ${status.total} 个素材`
            : "索引空闲"}
      </Typography.Text>
      {status.running ? (
        <Progress
          percent={status.total ? Math.round((status.done / status.total) * 100) : 0}
          size="small"
          style={{ width: 180 }}
        />
      ) : null}
      {status.running ? (
        <Button size="small" onClick={togglePause}>
          {status.paused ? "继续" : "暂停"}
        </Button>
      ) : null}
    </Flex>
  );
}