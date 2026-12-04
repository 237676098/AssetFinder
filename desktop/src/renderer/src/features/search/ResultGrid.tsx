import { Empty, Spin } from "antd";
import { useVirtualizer } from "@tanstack/react-virtual";
import { useEffect, useRef } from "react";

import { AssetCardView } from "./AssetCardView";
import type { AssetCard } from "../../../../shared/types";

interface Props {
  items: AssetCard[];
  onSelect: (assetId: string) => void;
  hasNextPage: boolean;
  fetchNextPage: () => void;
  isLoading: boolean;
}

export function ResultGrid({
  items,
  onSelect,
  hasNextPage,
  fetchNextPage,
  isLoading,
}: Props) {
  const parentRef = useRef<HTMLDivElement>(null);
  const rowVirtualizer = useVirtualizer({
    count: items.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 180,
    overscan: 5,
  });

  useEffect(() => {
    const element = parentRef.current;
    if (!element) {
      return;
    }
    const onScroll = () => {
      if (
        hasNextPage &&
        element.scrollTop + element.clientHeight >= element.scrollHeight - 600
      ) {
        fetchNextPage();
      }
    };
    element.addEventListener("scroll", onScroll);
    return () => element.removeEventListener("scroll", onScroll);
  }, [hasNextPage, fetchNextPage]);

  if (isLoading) {
    return <Spin />;
  }
  if (!items.length) {
    return <Empty description="暂无素材" />;
  }

  return (
    <div ref={parentRef} style={{ height: "70vh", overflow: "auto" }}>
      <div style={{ height: `${rowVirtualizer.getTotalSize()}px`, position: "relative" }}>
        {rowVirtualizer.getVirtualItems().map((virtualRow) => (
          <div
            key={virtualRow.key}
            style={{
              position: "absolute",
              top: 0,
              left: 0,
              width: "100%",
              transform: `translateY(${virtualRow.start}px)`,
            }}
          >
            <AssetCardView card={items[virtualRow.index]} onSelect={onSelect} />
          </div>
        ))}
      </div>
    </div>
  );
}
