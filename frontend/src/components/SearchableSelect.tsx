/**
 * Compact, searchable single-choice dropdown (shared design-system control). A button shows the
 * current choice; it opens a panel with a search box (ARIA combobox) and a scrollable list box, so
 * it stays narrow however many options there are. Keyboard: Arrow Down/Up or Enter opens; in the
 * panel Arrow keys move, Home/End jump, Enter chooses, Escape closes and returns focus. Works in
 * right-to-left and left-to-right layouts (logical positioning only).
 */
import { Check, ChevronDown, Search } from "lucide-react";
import { type KeyboardEvent, useEffect, useId, useMemo, useRef, useState } from "react";

export interface SelectOption {
  value: string;
  label: string;
}

/** Case- and diacritic-insensitive match on the label or the value. */
function matches(option: SelectOption, term: string): boolean {
  if (!term) return true;
  const fold = (text: string) =>
    text
      .normalize("NFKD")
      .replace(/[\u0300-\u036f\u064b-\u065f]/g, "")
      .toLocaleLowerCase();
  const needle = fold(term.trim());
  return fold(option.label).includes(needle) || fold(option.value).includes(needle);
}

export function SearchableSelect({
  label,
  value,
  options,
  onChange,
  searchLabel,
  noResults,
  testId,
}: {
  /** Accessible name of the control (shown by the caller as a visible label where needed). */
  label: string;
  value: string;
  options: SelectOption[];
  onChange: (value: string) => void;
  searchLabel: string;
  noResults: string;
  testId?: string;
}) {
  const [open, setOpen] = useState(false);
  const [term, setTerm] = useState("");
  const [active, setActive] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const id = useId();
  const listId = `${id}-list`;
  const selected = options.find((option) => option.value === value);
  const visible = useMemo(() => options.filter((option) => matches(option, term)), [options, term]);

  const show = () => {
    setTerm("");
    setActive(
      Math.max(
        0,
        options.findIndex((option) => option.value === value),
      ),
    );
    setOpen(true);
  };
  const close = (focusTrigger: boolean) => {
    setOpen(false);
    if (focusTrigger) trigger.current?.focus();
  };
  const choose = (option: SelectOption | undefined) => {
    if (!option) return;
    if (option.value !== value) onChange(option.value);
    close(true);
  };

  // A pointer press outside the control closes it without choosing.
  useEffect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    return () => document.removeEventListener("pointerdown", onPointer);
  }, [open]);

  // Keep the highlighted option in view while moving with the keyboard.
  useEffect(() => {
    if (!open) return;
    const element = list.current?.querySelector<HTMLElement>(`[data-index="${active}"]`);
    element?.scrollIntoView?.({ block: "nearest" });
  }, [active, open]);

  const onTriggerKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (["ArrowDown", "ArrowUp"].includes(event.key)) {
      event.preventDefault();
      show();
    }
  };
  const onSearchKey = (event: KeyboardEvent<HTMLInputElement>) => {
    const last = visible.length - 1;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((index) => (index >= last ? 0 : index + 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((index) => (index <= 0 ? Math.max(0, last) : index - 1));
    } else if (event.key === "Home" && !term) {
      event.preventDefault();
      setActive(0);
    } else if (event.key === "End" && !term) {
      event.preventDefault();
      setActive(Math.max(0, last));
    } else if (event.key === "Enter") {
      event.preventDefault();
      choose(visible[active]);
    } else if (event.key === "Escape") {
      event.preventDefault();
      close(true);
    } else if (event.key === "Tab") {
      setOpen(false);
    }
  };

  return (
    <div ref={root} className="relative max-w-full" data-testid={testId}>
      <button
        ref={trigger}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`${label}: ${selected?.label ?? value}`}
        aria-controls={open ? listId : undefined}
        onClick={() => (open ? close(false) : show())}
        onKeyDown={onTriggerKey}
        className="ui-select inline-flex max-w-full min-w-44 items-center justify-between gap-2 text-start max-sm:w-full"
        data-testid={testId && `${testId}-button`}
      >
        <span className="truncate font-medium">{selected?.label ?? value}</span>
        <ChevronDown aria-hidden className="size-4 shrink-0 text-fg-muted" />
      </button>
      {open && (
        <div
          className="absolute end-0 top-full z-40 mt-1 w-72 max-w-[calc(100vw-2rem)] rounded-card border border-line bg-surface p-2 shadow-card max-sm:start-0 max-sm:w-full"
          data-testid={testId && `${testId}-panel`}
        >
          <span className="relative mb-2 block">
            <Search
              aria-hidden
              className="pointer-events-none absolute start-2.5 top-1/2 size-4 -translate-y-1/2 text-fg-muted"
            />
            <input
              type="search"
              role="combobox"
              aria-label={searchLabel}
              aria-expanded
              aria-controls={listId}
              aria-autocomplete="list"
              aria-activedescendant={visible[active] ? `${id}-${active}` : undefined}
              autoFocus
              className="ui-input w-full ps-8"
              value={term}
              maxLength={60}
              onChange={(event) => {
                setTerm(event.target.value);
                setActive(0);
              }}
              onKeyDown={onSearchKey}
            />
          </span>
          <ul
            ref={list}
            id={listId}
            role="listbox"
            aria-label={label}
            className="max-h-64 overflow-y-auto overscroll-contain"
          >
            {visible.length === 0 && (
              <li role="presentation" className="px-3 py-2 text-sm text-fg-muted">
                {noResults}
              </li>
            )}
            {visible.map((option, index) => {
              const isSelected = option.value === value;
              return (
                <li
                  key={option.value}
                  id={`${id}-${index}`}
                  role="option"
                  aria-selected={isSelected}
                  data-index={index}
                  onPointerDown={(event) => event.preventDefault()}
                  onPointerMove={() => setActive(index)}
                  onClick={() => choose(option)}
                  className={`flex cursor-pointer items-center justify-between gap-2 rounded-control px-3 py-2 text-sm ${
                    index === active ? "bg-surface-2 text-fg" : "text-fg-muted"
                  } ${isSelected ? "font-semibold text-fg" : ""}`}
                >
                  <span className="min-w-0 break-words">{option.label}</span>
                  {isSelected && <Check aria-hidden className="size-4 shrink-0 text-walnut" />}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
