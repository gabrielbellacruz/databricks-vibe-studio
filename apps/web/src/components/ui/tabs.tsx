import * as React from "react";
import { cn } from "@/lib/utils";

export interface TabItem<T extends string> {
  id: T;
  label: React.ReactNode;
  badge?: React.ReactNode;
}

/** Abas acessíveis (WAI-ARIA tabs): setas ←/→, Home/End; o painel fica a cargo de <TabPanel>. */
export function Tabs<T extends string>({
  items,
  value,
  onChange,
  idPrefix,
  className,
  label,
}: {
  items: TabItem<T>[];
  value: T;
  onChange: (v: T) => void;
  idPrefix: string;
  className?: string;
  label: string;
}) {
  const refs = React.useRef<Record<string, HTMLButtonElement | null>>({});
  function move(delta: number | "home" | "end") {
    const idx = items.findIndex((i) => i.id === value);
    const n = items.length;
    const next = delta === "home" ? 0 : delta === "end" ? n - 1 : (idx + delta + n) % n;
    onChange(items[next].id);
    refs.current[items[next].id]?.focus();
  }
  return (
    <div role="tablist" aria-label={label} className={cn("flex gap-1 border-b", className)}>
      {items.map((it) => {
        const selected = it.id === value;
        return (
          <button
            key={it.id}
            ref={(el) => {
              refs.current[it.id] = el;
            }}
            role="tab"
            type="button"
            id={`${idPrefix}-tab-${it.id}`}
            aria-selected={selected}
            aria-controls={`${idPrefix}-panel-${it.id}`}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(it.id)}
            onKeyDown={(e) => {
              if (e.key === "ArrowRight") move(1);
              else if (e.key === "ArrowLeft") move(-1);
              else if (e.key === "Home") move("home");
              else if (e.key === "End") move("end");
              else return;
              e.preventDefault();
            }}
            className={cn(
              "-mb-px inline-flex items-center gap-2 border-b-2 px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              selected ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            {it.label}
            {it.badge}
          </button>
        );
      })}
    </div>
  );
}

export function TabPanel({
  idPrefix,
  id,
  active,
  children,
  className,
}: {
  idPrefix: string;
  id: string;
  active: boolean;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      role="tabpanel"
      id={`${idPrefix}-panel-${id}`}
      aria-labelledby={`${idPrefix}-tab-${id}`}
      hidden={!active}
      className={className}
    >
      {active ? children : null}
    </div>
  );
}
