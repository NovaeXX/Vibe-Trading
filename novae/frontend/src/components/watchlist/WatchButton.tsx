import { Star } from "lucide-react";
import type { MouseEvent } from "react";

import {
  instrumentIdFromStock,
  useWatchlist,
  type WatchableStock,
  type WatchlistSource,
} from "./WatchlistContext";

export function WatchButton({
  stock,
  source,
}: {
  stock: WatchableStock;
  source: WatchlistSource;
}) {
  const watchlist = useWatchlist();
  const watched = watchlist.isWatched(instrumentIdFromStock(stock));
  const label = `${watched ? "取消关注" : "关注"} ${stock.name}`;
  const handleClick = (event: MouseEvent<HTMLButtonElement>) => {
    event.preventDefault();
    event.stopPropagation();
    watchlist.toggle(stock, source);
  };

  return (
    <button
      className="watch-button"
      data-active={watched}
      type="button"
      aria-label={label}
      title={label}
      onClick={handleClick}
    >
      <Star aria-hidden="true" fill={watched ? "currentColor" : "none"} size={16} />
    </button>
  );
}
