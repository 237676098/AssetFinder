import { SearchOutlined } from "@ant-design/icons";
import { Flex, Input, Spin, Tag, Typography } from "antd";
import type { ClipboardEvent } from "react";

interface Props {
  value: string;
  onChange: (value: string) => void;
  onSubmit: (value: string) => void;
  onPasteImage: (file: File) => void;
  semantic: boolean;
  total: number;
  searching?: boolean;
  pasting?: boolean;
}

export function SearchBar({
  value,
  onChange,
  onSubmit,
  onPasteImage,
  semantic,
  total,
  searching = false,
  pasting = false,
}: Props) {
  const handlePaste = (event: ClipboardEvent<HTMLInputElement>) => {
    const items = Array.from(event.clipboardData.items);
    const file =
      event.clipboardData.files[0] ??
      items
        .find((item) => item.kind === "file" && item.type.startsWith("image/"))
        ?.getAsFile();
    if (!file || !file.type.startsWith("image/")) {
      return;
    }
    event.preventDefault();
    onPasteImage(file);
  };

  return (
    <Flex vertical gap={6} style={{ width: "100%" }}>
      <Input
        size="large"
        allowClear
        prefix={<SearchOutlined />}
        placeholder="描述你想要的素材，或直接粘贴图片搜索"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onPressEnter={() => onSubmit(value)}
        onPaste={handlePaste}
      />
      <Flex gap={8} align="center" wrap>
        <Typography.Text type="secondary">共 {total} 个结果</Typography.Text>
        {semantic ? <Tag color="blue">语义匹配</Tag> : null}
        {pasting ? (
          <>
            <Spin size="small" />
            <Typography.Text type="secondary">正在识别参考图…</Typography.Text>
          </>
        ) : searching ? (
          <>
            <Spin size="small" />
            <Typography.Text type="secondary">搜索中…</Typography.Text>
          </>
        ) : null}
        <Typography.Text type="secondary">支持 Ctrl+V 粘贴图片搜索</Typography.Text>
      </Flex>
    </Flex>
  );
}