import { CloseOutlined } from "@ant-design/icons";
import { Button, Flex, Segmented, Typography } from "antd";

interface Props {
  thumbUrl: string;
  hasText: boolean;
  weights: "image" | "balanced";
  onWeightsChange: (weights: "image" | "balanced") => void;
  onClear: () => void;
}

export function ImageQueryChip({
  thumbUrl,
  hasText,
  weights,
  onWeightsChange,
  onClear,
}: Props) {
  return (
    <Flex
      align="center"
      gap={10}
      style={{ padding: "4px 8px", borderRadius: 8, border: "1px solid rgba(255,255,255,0.12)" }}
    >
      <img src={thumbUrl} alt="参考图" style={{ width: 40, height: 40, objectFit: "cover" }} />
      <Typography.Text>参考图</Typography.Text>
      {hasText ? (
        <Segmented
          size="small"
          value={weights}
          onChange={(value) => onWeightsChange(value as "image" | "balanced")}
          options={[
            { label: "以图为主", value: "image" },
            { label: "图文并重", value: "balanced" },
          ]}
        />
      ) : null}
      <Button size="small" type="text" icon={<CloseOutlined />} onClick={onClear} />
    </Flex>
  );
}