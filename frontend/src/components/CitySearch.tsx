import { Loader2, MapPin, Search } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

import { useCitySearch } from "../api/hooks";
import type { CitySearchHit } from "../api/types";
import { fmtCompact } from "../lib/format";

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

/** Accessible combobox (WAI-ARIA 1.2 pattern): type, arrow keys, Enter, Escape. */
export default function CitySearch({ onSelect, placeholder, shortcut = true, clearOnSelect = false }: {
  onSelect: (city: CitySearchHit) => void;
  placeholder?: string;
  /** Empty the box after a pick (for "add another" inputs). */
  clearOnSelect?: boolean;
  /** Focus with the "/" key (only the main search should). */
  shortcut?: boolean;
}) {
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const query = useDebounced(text, 250);
  const { data, isFetching, isError, error } = useCitySearch(query);
  const listId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const hits = query.trim().length >= 2 ? (data ?? []) : [];

  useEffect(() => setActive(0), [query]);

  // "/" focuses the search, like many map apps.
  useEffect(() => {
    if (!shortcut) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "/" && document.activeElement?.tagName !== "INPUT") {
        e.preventDefault();
        inputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [shortcut]);

  const choose = (hit: CitySearchHit) => {
    onSelect(hit);
    setText(clearOnSelect ? "" : `${hit.name}, ${hit.country_name}`);
    setOpen(false);
    inputRef.current?.blur();
  };

  return (
    <div className="relative w-full max-w-md">
      <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" aria-hidden />
      <input
        ref={inputRef}
        type="search"
        role="combobox"
        aria-expanded={open && hits.length > 0}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={open && hits[active] ? `${listId}-${hits[active].id}` : undefined}
        aria-label="Search cities"
        placeholder={placeholder ?? "Search any city…  ( / )"}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setActive((a) => Math.min(a + 1, hits.length - 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((a) => Math.max(a - 1, 0));
          } else if (e.key === "Enter" && hits[active]) {
            e.preventDefault();
            choose(hits[active]);
          } else if (e.key === "Escape") setOpen(false);
        }}
        className="h-10 w-full rounded-lg border border-slate-200 bg-white pl-9 pr-9 text-sm shadow-sm outline-none ring-orange-500/30 placeholder:text-slate-400 focus:border-orange-400 focus:ring-4"
      />
      {isFetching && <Loader2 className="absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 animate-spin text-slate-400" aria-hidden />}
      {open && query.trim().length >= 2 && (
        <ul
          id={listId}
          role="listbox"
          className="absolute z-30 mt-1 max-h-80 w-full overflow-auto rounded-lg border border-slate-200 bg-white py-1 shadow-lg"
        >
          {isError && <li className="px-3 py-2 text-sm text-red-600">{(error as Error).message}</li>}
          {!isError && !isFetching && hits.length === 0 && (
            <li className="px-3 py-2 text-sm text-slate-500">No cities match “{query}”</li>
          )}
          {hits.map((h, i) => (
            <li
              key={h.id}
              id={`${listId}-${h.id}`}
              role="option"
              aria-selected={i === active}
              onMouseDown={(e) => {
                e.preventDefault();
                choose(h);
              }}
              onMouseEnter={() => setActive(i)}
              className={`flex cursor-pointer items-center gap-2 px-3 py-2 text-sm ${i === active ? "bg-orange-50" : ""}`}
            >
              <MapPin className="h-4 w-4 shrink-0 text-slate-400" aria-hidden />
              <span className="min-w-0 flex-1 truncate">
                <span className="font-medium text-slate-900">{h.name}</span>
                <span className="text-slate-500">
                  {h.admin1_name && h.admin1_name !== h.name ? `, ${h.admin1_name}` : ""}, {h.country_name}
                </span>
              </span>
              {h.population != null && <span className="text-xs tabular-nums text-slate-400">{fmtCompact(h.population)}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
