import { useVirtualizer } from "@tanstack/react-virtual";
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type ReactNode,
} from "react";

import { ColumnHeader } from "./ColumnHeader";
import { MobileRankingList, sortRankingRows } from "./MobileRankingList";

export type SortDirection = "desc" | "asc";

export interface RankingSort {
  columnId: string;
  direction: SortDirection;
}

export interface RankingColumn<Row> {
  id: string;
  label: string;
  width: number;
  align?: "left" | "right" | "center";
  stickyLeft?: number;
  className?: string;
  sortValue?: (row: Row) => string | number | null | undefined;
  render: (row: Row) => ReactNode;
}

export interface RankingTableProps<Row extends { code: string }> {
  rows: Row[];
  columns: RankingColumn<Row>[];
  sort: RankingSort | null;
  onSortChange: (sort: RankingSort | null) => void;
  onSelect: (row: Row) => void;
  selectedCode?: string | null;
  emptyMessage?: string;
  onVisibleCodes?: (codes: string[]) => void;
  initialScrollOffset?: number;
  onScrollOffsetChange?: (offset: number) => void;
}

function useMobileBreakpoint() {
  const [isMobile, setIsMobile] = useState(() =>
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia("(max-width: 767px)").matches
      : false,
  );

  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const mediaQuery = window.matchMedia("(max-width: 767px)");
    const onChange = () => setIsMobile(mediaQuery.matches);
    onChange();
    mediaQuery.addEventListener?.("change", onChange);
    return () => mediaQuery.removeEventListener?.("change", onChange);
  }, []);

  return isMobile;
}

function DesktopRankingTable<Row extends { code: string }>({
  rows,
  columns,
  sort,
  onSortChange,
  onSelect,
  selectedCode = null,
  onVisibleCodes,
  initialScrollOffset = 0,
  onScrollOffsetChange,
}: Omit<RankingTableProps<Row>, "emptyMessage">) {
  const viewportRef = useRef<HTMLDivElement>(null);
  const sortedRows = useMemo(() => sortRankingRows(rows, columns, sort), [columns, rows, sort]);
  const gridTemplateColumns = columns.map((column) => `${column.width}px`).join(" ");
  const tableWidth = columns.reduce((total, column) => total + column.width, 0);
  const virtualizer = useVirtualizer({
    count: sortedRows.length,
    getScrollElement: () => viewportRef.current,
    estimateSize: () => 52,
    overscan: 5,
    initialOffset: initialScrollOffset,
    initialRect: { width: 1200, height: 560 },
  });
  const virtualRows = virtualizer.getVirtualItems();
  const renderedRows = virtualRows.length
    ? virtualRows
    : sortedRows.slice(0, 20).map((_, index) => ({
        index,
        key: index,
        start: index * 52,
        end: (index + 1) * 52,
        size: 52,
        lane: 0,
      }));
  const visibleSignature = renderedRows
    .map((item) => sortedRows[item.index]?.code)
    .filter(Boolean)
    .join(",");

  useEffect(() => {
    onVisibleCodes?.(visibleSignature ? visibleSignature.split(",") : []);
  }, [onVisibleCodes, visibleSignature]);

  const activateRow = (event: KeyboardEvent<HTMLDivElement>, row: Row) => {
    if (event.target !== event.currentTarget) return;
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onSelect(row);
    }
  };

  return (
    <div className="ranking-table-frame">
      <div
        className="ranking-viewport"
        ref={viewportRef}
        role="table"
        aria-rowcount={sortedRows.length + 1}
        onScroll={(event) => onScrollOffsetChange?.(event.currentTarget.scrollTop)}
      >
        <div className="ranking-header" role="row" style={{ gridTemplateColumns, width: tableWidth }}>
          {columns.map((column) => (
            <div
              className={`ranking-cell ranking-header-cell align-${column.align ?? "left"}${column.stickyLeft !== undefined ? " is-sticky" : ""} ${column.className ?? ""}`}
              key={column.id}
              role="columnheader"
              style={column.stickyLeft !== undefined ? ({ "--sticky-left": `${column.stickyLeft}px` } as CSSProperties) : undefined}
            >
              <ColumnHeader id={column.id} label={column.label} sortable={Boolean(column.sortValue)} sort={sort} onChange={onSortChange} />
            </div>
          ))}
        </div>
        <div className="ranking-virtual-body" style={{ height: virtualizer.getTotalSize() + 42, width: tableWidth }}>
          {renderedRows.map((virtualRow) => {
            const row = sortedRows[virtualRow.index];
            return (
              <div
                className="ranking-row"
                data-selected={row.code === selectedCode}
                data-testid="ranking-row"
                key={row.code}
                role="row"
                tabIndex={0}
                aria-rowindex={virtualRow.index + 2}
                onClick={() => onSelect(row)}
                onKeyDown={(event) => activateRow(event, row)}
                style={{ gridTemplateColumns, width: tableWidth, height: virtualRow.size, transform: `translateY(${virtualRow.start + 42}px)` }}
              >
                {columns.map((column) => (
                  <div
                    className={`ranking-cell align-${column.align ?? "left"}${column.stickyLeft !== undefined ? " is-sticky" : ""} ${column.className ?? ""}`}
                    key={column.id}
                    role="cell"
                    style={column.stickyLeft !== undefined ? ({ "--sticky-left": `${column.stickyLeft}px` } as CSSProperties) : undefined}
                  >
                    {column.render(row)}
                  </div>
                ))}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

export function RankingTable<Row extends { code: string }>({
  rows,
  columns,
  sort,
  onSortChange,
  onSelect,
  selectedCode = null,
  emptyMessage = "当前筛选条件下暂无股票",
  onVisibleCodes,
  initialScrollOffset = 0,
  onScrollOffsetChange,
}: RankingTableProps<Row>) {
  const isMobile = useMobileBreakpoint();

  if (rows.length === 0) return <div className="ranking-empty">{emptyMessage}</div>;

  const sharedProps = {
    rows,
    columns,
    sort,
    onSortChange,
    onSelect,
    selectedCode,
    onVisibleCodes,
    initialScrollOffset,
    onScrollOffsetChange,
  };

  return isMobile ? <MobileRankingList {...sharedProps} /> : <DesktopRankingTable {...sharedProps} />;
}
