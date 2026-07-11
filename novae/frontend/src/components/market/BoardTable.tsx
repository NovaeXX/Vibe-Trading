import { ArrowUpRight } from "lucide-react";

import type { BoardKind, BoardSnapshot, SectionState } from "../../lib/api";

export interface RadarBoardFilter {
  kind: BoardKind;
  code: string;
  name: string;
}

function formatPct(value: number | null): string {
  if (value === null) return "--";
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}%`;
}

function movementClass(value: number | null): string {
  if (value === null || value === 0) return "market-flat";
  return value > 0 ? "market-up" : "market-down";
}

interface BoardTableProps {
  title: string;
  eyebrow: string;
  unavailableText: string;
  rows: BoardSnapshot[];
  state: SectionState;
  onSelect?: (filter: RadarBoardFilter) => void;
}

export function BoardTable({
  title,
  eyebrow,
  unavailableText,
  rows,
  state,
  onSelect,
}: BoardTableProps) {
  return (
    <section className="board-section" aria-labelledby={`${rows[0]?.kind ?? title}-title`}>
      <header className="section-heading compact-heading">
        <div>
          <p>{eyebrow}</p>
          <h2 id={`${rows[0]?.kind ?? title}-title`}>{title}</h2>
        </div>
        {state === "stale" && <span className="section-state">缓存数据</span>}
      </header>

      {state === "unavailable" && rows.length === 0 ? (
        <div className="section-unavailable">{unavailableText}</div>
      ) : (
        <div className="board-table-scroll">
          <table className="board-table">
            <thead>
              <tr>
                <th scope="col">排名</th>
                <th scope="col">板块</th>
                <th scope="col">涨跌幅</th>
                <th scope="col">上涨 / 下跌</th>
                <th scope="col">领涨股</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.code}>
                  <td>{row.rank}</td>
                  <td>
                    <button
                      className="board-link"
                      type="button"
                      aria-label={`查看${row.name}并进入实时雷达`}
                      onClick={() =>
                        onSelect?.({ kind: row.kind, code: row.code, name: row.name })
                      }
                    >
                      <span>{row.name}</span>
                      <ArrowUpRight aria-hidden="true" size={14} />
                    </button>
                  </td>
                  <td className={movementClass(row.pct)}>{formatPct(row.pct)}</td>
                  <td>
                    {row.up_count ?? "--"} / {row.down_count ?? "--"}
                  </td>
                  <td>
                    <span className="leader-name">{row.leader ?? "--"}</span>
                    {row.leader_pct !== null && (
                      <span className={movementClass(row.leader_pct)}>
                        {formatPct(row.leader_pct)}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
