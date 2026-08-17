import { ArrowDown, ArrowUp, ArrowUpDown, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";

import type { RankingColumn, RankingSort } from "./RankingTable";

export interface MobileRankingLayout<Row> {
  primaryColumnIds: readonly [string, string, string];
  variant?: "default" | "auction" | "portfolio";
  mobileLabels?: Readonly<Partial<Record<string, string>>>;
  secondaryColumnId?: string;
  secondaryColumnIds?: readonly string[];
  alert?: {
    columnId: string;
    isVisible: (row: Row) => boolean;
  };
}

interface MobileRankingListProps<Row extends { code: string }> {
  rows: Row[];
  columns: RankingColumn<Row>[];
  sort: RankingSort | null;
  onSortChange: (sort: RankingSort | null) => void;
  onSelect: (row: Row) => void;
  selectedCode?: string | null;
  onVisibleCodes?: (codes: string[]) => void;
  initialScrollOffset?: number;
  onScrollOffsetChange?: (offset: number) => void;
  onViewportChange?: (viewport: HTMLDivElement | null) => void;
  hideSortControls?: boolean;
  mobileLayout?: MobileRankingLayout<Row>;
}

function compareValues(
  left: string | number | null | undefined,
  right: string | number | null | undefined,
): number {
  if (left === null || left === undefined) return right === null || right === undefined ? 0 : 1;
  if (right === null || right === undefined) return -1;
  if (typeof left === "number" && typeof right === "number") return left - right;
  return String(left).localeCompare(String(right), "zh-CN");
}

export function sortRankingRows<Row>(
  rows: Row[],
  columns: RankingColumn<Row>[],
  sort: RankingSort | null,
): Row[] {
  if (!sort) return rows;
  const column = columns.find((item) => item.id === sort.columnId);
  if (!column?.sortValue) return rows;
  const direction = sort.direction === "desc" ? -1 : 1;
  return rows
    .map((row, index) => ({ row, index }))
    .sort((left, right) => {
      const compared = compareValues(column.sortValue?.(left.row), column.sortValue?.(right.row));
      return compared === 0 ? left.index - right.index : compared * direction;
    })
    .map((item) => item.row);
}

const preferredMobileColumns = [
  "price",
  "score",
  "confidence",
  "stage",
  "risk",
  "entry",
  "growth",
  "fund",
  "sector",
  "source",
  "history",
];

const MOBILE_RANKING_GEOMETRY = {
  default: {
    rowHeight: 156,
    cardHeight: 148,
    headingHeight: 36,
    primaryHeight: 42,
    metaHeight: 36,
  },
  auction: {
    rowHeight: 172,
    cardHeight: 164,
    headingHeight: 36,
    primaryHeight: 42,
    metaHeight: 52,
  },
  portfolio: {
    rowHeight: 208,
    cardHeight: 200,
    headingHeight: 36,
    primaryHeight: 42,
    metaHeight: 88,
  },
} as const;

export function MobileRankingList<Row extends { code: string }>({
  rows,
  columns,
  sort,
  onSortChange,
  onSelect,
  selectedCode = null,
  onVisibleCodes,
  initialScrollOffset = 0,
  onScrollOffsetChange,
  onViewportChange,
  hideSortControls = false,
  mobileLayout,
}: MobileRankingListProps<Row>) {
  const [sortOpen, setSortOpen] = useState(false);
  const viewportRef = useRef<HTMLDivElement>(null);
  const setViewportRef = useCallback((viewport: HTMLDivElement | null) => {
    viewportRef.current = viewport;
    onViewportChange?.(viewport);
  }, [onViewportChange]);
  const variant = mobileLayout?.variant ?? "default";
  const {
    rowHeight,
    cardHeight,
    headingHeight,
    primaryHeight,
    metaHeight,
  } = MOBILE_RANKING_GEOMETRY[variant];
  const mobileRankingGeometry = {
    "--mobile-ranking-row-height": `${rowHeight}px`,
    "--mobile-ranking-card-height": `${cardHeight}px`,
    "--mobile-ranking-heading-height": `${headingHeight}px`,
    "--mobile-ranking-primary-height": `${primaryHeight}px`,
    "--mobile-ranking-meta-height": `${metaHeight}px`,
  } as CSSProperties;
  const sortedRows = useMemo(() => sortRankingRows(rows, columns, sort), [columns, rows, sort]);
  const sortableColumns = columns.filter((column) => column.sortValue);
  const rankColumn = columns.find((column) => column.id === "rank");
  const stockColumn = columns.find((column) => column.id === "stock");
  const resolvedLayout = useMemo(() => {
    const columnById = new Map(columns.map((column) => [column.id, column]));
    const fallback = preferredMobileColumns
      .map((id) => columnById.get(id))
      .filter((column): column is RankingColumn<Row> => Boolean(column));
    const primary = mobileLayout
      ? mobileLayout.primaryColumnIds
          .map((id) => columnById.get(id))
          .filter((column): column is RankingColumn<Row> => Boolean(column))
      : fallback.slice(0, 3);
    return {
      primary,
      secondary: mobileLayout?.secondaryColumnIds
        ? mobileLayout.secondaryColumnIds
            .map((id) => columnById.get(id))
            .filter((column): column is RankingColumn<Row> => Boolean(column))
        : mobileLayout?.secondaryColumnId
          ? [columnById.get(mobileLayout.secondaryColumnId)].filter(
              (column): column is RankingColumn<Row> => Boolean(column),
            )
          : fallback[3]
            ? [fallback[3]]
            : [],
      alert: mobileLayout?.alert
        ? columnById.get(mobileLayout.alert.columnId)
        : undefined,
    };
  }, [columns, mobileLayout]);
  const virtualizer = useVirtualizer({
    count: sortedRows.length,
    getScrollElement: () => viewportRef.current,
    estimateSize: () => rowHeight,
    overscan: 4,
    initialOffset: initialScrollOffset,
    initialRect: { width: 390, height: 640 },
  });
  const virtualRows = virtualizer.getVirtualItems();
  const renderedRows = virtualRows.length
    ? virtualRows
    : sortedRows.slice(0, 20).map((_, index) => ({
        index,
        key: index,
        start: index * rowHeight,
        end: (index + 1) * rowHeight,
        size: rowHeight,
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
  const sortLabel = sortableColumns.find((column) => column.id === sort?.columnId)?.label;

  return (
    <>
      <section className="mobile-ranking-list" data-variant={variant} aria-label="移动榜单" style={mobileRankingGeometry}>
        {!hideSortControls ? (
          <div className="mobile-ranking-controls">
            <button className="mobile-sort-trigger" type="button" aria-label="打开排序" onClick={() => setSortOpen(true)}>
              <ArrowUpDown aria-hidden="true" size={17} />
              <span>{sortLabel ? `${sortLabel} · ${sort?.direction === "asc" ? "升序" : "降序"}` : "默认排序"}</span>
            </button>
          </div>
        ) : null}
        <div
          className="mobile-ranking-viewport"
          ref={setViewportRef}
          role="list"
          onScroll={(event) => onScrollOffsetChange?.(event.currentTarget.scrollTop)}
        >
          <div className="mobile-ranking-virtual-body" style={{ height: virtualizer.getTotalSize() }}>
            {renderedRows.map((virtualRow) => {
              const row = sortedRows[virtualRow.index];
              const showAlert = Boolean(
                resolvedLayout.alert && mobileLayout?.alert?.isVisible(row),
              );
              return (
                <div
                  className="mobile-ranking-card"
                  data-index={virtualRow.index}
                  data-selected={row.code === selectedCode}
                  data-testid="mobile-ranking-row"
                  key={row.code}
                  role="listitem"
                  tabIndex={0}
                  aria-label={`打开 ${row.code} 详情`}
                  onClick={() => onSelect(row)}
                  onKeyDown={(event) => activateRow(event, row)}
                  style={{ height: rowHeight, transform: `translateY(${virtualRow.start}px)` }}
                >
                  <div data-testid={`mobile-ranking-row-${row.code}`} className="mobile-ranking-card-inner">
                    <div className="mobile-ranking-card-heading">
                      {rankColumn ? <div className="mobile-rank">{rankColumn.render(row)}</div> : null}
                      <div className="mobile-stock">{stockColumn?.render(row) ?? row.code}</div>
                    </div>
                    <dl className="mobile-ranking-primary">
                      {resolvedLayout.primary.map((column) => (
                        <div data-mobile-field={column.id} key={column.id}>
                          <dt>{mobileLayout?.mobileLabels?.[column.id] ?? column.label}</dt>
                          <dd>{column.render(row)}</dd>
                        </div>
                      ))}
                    </dl>
                    {resolvedLayout.secondary.length || showAlert ? (
                      <div className="mobile-ranking-meta">
                        {resolvedLayout.secondary.map((column) => (
                          <span data-mobile-field={column.id} key={column.id}>
                            <small>{mobileLayout?.mobileLabels?.[column.id] ?? column.label}</small>
                            <span className="mobile-ranking-meta-value">
                              {column.render(row)}
                            </span>
                          </span>
                        ))}
                        {showAlert && resolvedLayout.alert ? (
                          <span
                            className="mobile-ranking-alert"
                            data-mobile-field={resolvedLayout.alert.id}
                          >
                            {resolvedLayout.alert.render(row)}
                          </span>
                        ) : null}
                      </div>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {!hideSortControls && sortOpen ? (
        <div className="ranking-sheet-backdrop" onMouseDown={(event) => event.target === event.currentTarget && setSortOpen(false)}>
          <section className="ranking-sheet ranking-sort-sheet" role="dialog" aria-modal="true" aria-labelledby="ranking-sort-title" onKeyDown={(event) => event.key === "Escape" && setSortOpen(false)}>
            <header className="ranking-sheet-header">
              <h2 id="ranking-sort-title">排序方式</h2>
              <button type="button" aria-label="关闭排序" title="关闭" onClick={() => setSortOpen(false)}>
                <X aria-hidden="true" size={19} />
              </button>
            </header>
            <div className="ranking-sort-fields">
              <label>
                <span>排序指标</span>
                <select
                  aria-label="移动榜单排序"
                  value={sort?.columnId ?? ""}
                  onChange={(event) => {
                    const columnId = event.target.value;
                    onSortChange(columnId ? { columnId, direction: "desc" } : null);
                  }}
                >
                  <option value="">默认排序</option>
                  {sortableColumns.map((column) => <option key={column.id} value={column.id}>{column.label}</option>)}
                </select>
              </label>
              <button
                className="mobile-sort-direction"
                type="button"
                aria-label="切换排序方向"
                title="切换排序方向"
                disabled={!sort}
                onClick={() => sort && onSortChange({ ...sort, direction: sort.direction === "desc" ? "asc" : "desc" })}
              >
                {sort?.direction === "asc" ? <ArrowUp aria-hidden="true" size={17} /> : <ArrowDown aria-hidden="true" size={17} />}
              </button>
            </div>
            <footer className="ranking-sheet-actions">
              <button className="ranking-sheet-primary" type="button" aria-label="完成排序" onClick={() => setSortOpen(false)}>完成</button>
            </footer>
          </section>
        </div>
      ) : null}
    </>
  );
}
