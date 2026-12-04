import { Empty, Spin } from "antd";
import { useVirtualizer } from "@tanstack/react-virtual";
import { useEffect, useRef, useState } from "react";

import type { AssetCard } from "../../../../shared/types";
import { AssetCardView } from "./AssetCardView";

interface Props {
  items: AssetCard[];
  onSelect: (assetId: string) => void;
  hasNextPage: boolean;
  fetchNextPage: () => void;
  isLoading: boolean;
}

function useColumns(): number {
  const [columns, setColumns] = useState(window.innerWidth >= 1280 ? 4 : 3);
  useEffect(() => {
    const onResize = () => setColumns(window.innerWidth >= 1280 ? 4 : 3);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  return columns;
}

export function ResultGrid({
  items,
  onSelect,
  hasNextPage,
  fetchNextPage,
  isLoading,
}: Props) {
  const parentRef = useRef<HTMLDivElement>(null);
  const columns = useColumns();
  const rows = Math.ceil(items.length / columns);
  const rowVirtualizer = useVirtualizer({
    count: rows,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 230,
    overscan: 4,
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
    <div ref={parentRef} style={{ flex: 1, overflowY: "auto", overflowX: "hidden", minHeight: 0 }}>
      <div style={{ height: `${rowVirtualizer.getTotalSize()}px`, position: "relative" }}>
        {rowVirtualizer.getVirtualItems().map((virtualRow) => {
          const start = virtualRow.index * columns;
          return (
            <div
              key={virtualRow.key}
              style={{
                position: "absolute",
                top: 0,
                left: 0,
                width: "100%",
                transform: `translateY(${virtualRow.start}px)`,
                display: "grid",
                gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`,
                gap: 12,
                paddingBottom: 12,
              }}
            >
              {items.slice(start, start + columns).map((card) => (
                <AssetCardView key={card.id} card={card} onSelect={onSelect} />
              ))}
            </div>
          );
        })}
      </div>
    </div>
  );
}
