import { Alert, Button, Space, Typography } from "antd";

interface Props {
  state: string;
  onDownload: () => void;
}

const LABELS: Record<string, string> = {
  missing: "下载语义模型",
  downloading: "下载中…",
  paused: "继续下载",
  loading: "加载中…",
  error: "重试下载",
};

export function ModelBanner({ state, onDownload }: Props) {
  if (state === "ready") {
    return null;
  }

  const busy = state === "downloading" || state === "loading";

  return (
    <Alert
      type="warning"
      showIcon
      message="语义模型尚未就绪"
      description={
        <Space direction="vertical" size={6} style={{ width: "100%" }}>
          <Typography.Text>
            未下载 CLIP 模型时，关键词检索与素材浏览可用，但自然语言语义检索和以图搜图会关闭。
          </Typography.Text>
          <Button size="small" disabled={busy} onClick={onDownload}>
            {LABELS[state] ?? "下载语义模型"}
          </Button>
        </Space>
      }
    />
  );
}