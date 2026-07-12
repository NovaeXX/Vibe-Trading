import { ArrowDown, ArrowUp, ChevronsUpDown } from "lucide-react";

import type { RankingSort } from "./RankingTable";

interface ColumnHeaderProps {
  id: string;
  label: string;
  sortable: boolean;
  sort: RankingSort | null;
  onChange: (next: RankingSort | null) => void;
}

export function ColumnHeader({
  id,
  label,
  sortable,
  sort,
  onChange,
}: ColumnHeaderProps) {
  if (!sortable) return <span className="column-label">{label}</span>;
  const active = sort?.columnId === id ? sort.direction : null;
  const next = active === null ? "desc" : active === "desc" ? "asc" : null;
  const action = next === "desc" ? "降序" : next === "asc" ? "升序" : "默认排序";

  return (
    <button
      className="column-sort-button"
      data-active={active !== null}
      type="button"
      aria-label={`${label}，当前${active === "desc" ? "降序" : active === "asc" ? "升序" : "默认顺序"}，点击切换为${action}`}
      title={`点击切换为${action}`}
      onClick={() =>
        onChange(next ? { columnId: id, direction: next } : null)
      }
    >
      <span>{label}</span>
      {active === "desc" ? (
        <ArrowDown aria-hidden="true" size={13} />
      ) : active === "asc" ? (
        <ArrowUp aria-hidden="true" size={13} />
      ) : (
        <ChevronsUpDown aria-hidden="true" size={13} />
      )}
    </button>
  );
}
