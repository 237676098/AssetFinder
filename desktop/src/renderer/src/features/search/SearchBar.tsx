import { PictureOutlined, SearchOutlined } from "@ant-design/icons";
import { Button, Flex, Input, Tag, Typography } from "antd";

interface Props {
  value: string;
  onChange: (value: string) => void;
  onSubmit: (value: string) => void;
  onPickImage: () => void;
  semantic: boolean;
  total: number;
}

export function SearchBar({
  value,
  onChange,
  onSubmit,
  onPickImage,
  semantic,
  total,
}: Props) {
  return (
    <Flex vertical gap={6} style={{ width: "100%" }}>
      <Flex gap={8} align="center">
        <Input
          size="large"
          allowClear
          prefix={<SearchOutlined />}
          placeholder="描述你想要的素材，如：可以贴到墙上的东西、发光的按钮"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onPressEnter={() => onSubmit(value)}
        />
        <Button size="large" icon={<PictureOutlined />} onClick={onPickImage}>
          以图搜图
        </Button>
      </Flex>
      <Flex gap={8} align="center">
        <Typography.Text type="secondary">共 {total} 个结果</Typography.Text>
        {semantic ? <Tag color="blue">语义匹配</Tag> : null}
      </Flex>
    </Flex>
  );
}