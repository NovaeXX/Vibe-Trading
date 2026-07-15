import { Info } from "lucide-react";
import { useState, type ReactNode } from "react";


export function InfoPopover({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  const [pinned, setPinned] = useState(false);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const open = pinned || hovered || focused;

  return (
    <span
      className="observation-info"
      data-open={open}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <button
        type="button"
        aria-label={label}
        aria-expanded={open}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        onClick={(event) => {
          if (pinned) event.currentTarget.blur();
          setPinned((current) => !current);
        }}
      >
        <Info aria-hidden="true" size={17} strokeWidth={1.8} />
      </button>
      {open ? (
        <span className="observation-info-panel" role="tooltip">
          {children}
        </span>
      ) : null}
    </span>
  );
}
