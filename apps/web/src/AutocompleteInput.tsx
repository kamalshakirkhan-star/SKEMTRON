import { useEffect, useId, useRef, useState, type ReactNode, type RefObject } from "react";

type Props<T> = {
  label: string;
  value: string;
  placeholder?: string;
  className?: string;
  optionClassName?: string;
  searchKey?: string | number;
  inputRef?: RefObject<HTMLInputElement | null>;
  debounceMs?: number;
  maxSuggestions?: number;
  search: (query: string, signal: AbortSignal) => Promise<T[]>;
  getKey: (option: T) => string;
  getLabel: (option: T) => string;
  renderOption: (option: T, query: string) => ReactNode;
  onChange: (value: string) => void;
  onSelect: (option: T) => void;
};

export function highlightMatches(text: string, query: string): ReactNode {
  const terms = query.trim().split(/\s+/).filter(Boolean).sort((a, b) => b.length - a.length);
  if (!terms.length) return text;
  const expression = new RegExp(`(${terms.map((term) => term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "gi");
  return text.split(expression).map((part, index) =>
    terms.some((term) => term.toLowerCase() === part.toLowerCase())
      ? <mark key={`${part}-${index}`}>{part}</mark>
      : part,
  );
}

export default function AutocompleteInput<T>({
  label,
  value,
  placeholder,
  className = "",
  optionClassName = "",
  searchKey = "",
  inputRef,
  debounceMs = 150,
  maxSuggestions = 20,
  search,
  getKey,
  getLabel,
  renderOption,
  onChange,
  onSelect,
}: Props<T>) {
  const generatedId = useId();
  const inputId = `${generatedId}-input`;
  const listId = `${generatedId}-list`;
  const rootRef = useRef<HTMLDivElement>(null);
  const internalInputRef = useRef<HTMLInputElement>(null);
  const optionRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const searchRef = useRef(search);
  const selectRef = useRef(onSelect);
  const labelRef = useRef(getLabel);
  const [focused, setFocused] = useState(false);
  const [dismissedValue, setDismissedValue] = useState<string | null>(null);
  const [options, setOptions] = useState<T[]>([]);
  const [activeIndex, setActiveIndex] = useState(-1);
  const [loading, setLoading] = useState(false);
  const [searchComplete, setSearchComplete] = useState(false);
  const [error, setError] = useState("");

  searchRef.current = search;
  selectRef.current = onSelect;
  labelRef.current = getLabel;

  const isOpen = focused && Boolean(value.trim()) && dismissedValue !== value;

  useEffect(() => {
    if (!isOpen) {
      setOptions([]);
      setLoading(false);
      setSearchComplete(false);
      setError("");
      setActiveIndex(-1);
      return;
    }

    const query = value.trim();
    const controller = new AbortController();
    setOptions([]);
    setLoading(false);
    setSearchComplete(false);
    setError("");
    setActiveIndex(-1);
    const timer = window.setTimeout(async () => {
      setLoading(true);
      try {
        const matches = await searchRef.current(query, controller.signal);
        if (!controller.signal.aborted) {
          setOptions(matches.slice(0, maxSuggestions));
          setActiveIndex(matches.length ? 0 : -1);
          setSearchComplete(true);
        }
      } catch (reason) {
        if (!controller.signal.aborted) {
          setOptions([]);
          setSearchComplete(true);
          setError(reason instanceof Error ? reason.message : "Search is unavailable. Try again.");
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }, debounceMs);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [value, isOpen, debounceMs, maxSuggestions, searchKey]);

  useEffect(() => {
    const closeOutside = (event: PointerEvent) => {
      if (event.target instanceof Node && !rootRef.current?.contains(event.target)) {
        setFocused(false);
      }
    };
    document.addEventListener("pointerdown", closeOutside);
    return () => document.removeEventListener("pointerdown", closeOutside);
  }, []);

  useEffect(() => {
    if (activeIndex >= 0) optionRefs.current[activeIndex]?.scrollIntoView({ block: "nearest" });
  }, [activeIndex]);

  const selectOption = (option: T) => {
    const selectedLabel = labelRef.current(option);
    setDismissedValue(selectedLabel);
    setOptions([]);
    setActiveIndex(-1);
    selectRef.current(option);
  };

  return (
    <div
      className={`autocomplete-input ${className}`.trim()}
      ref={rootRef}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setFocused(false);
      }}
    >
      <label htmlFor={inputId}>{label}</label>
      <input
        id={inputId}
        ref={(node) => {
          internalInputRef.current = node;
          if (inputRef) inputRef.current = node;
        }}
        type="search"
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={isOpen && (loading || searchComplete || options.length > 0)}
        aria-controls={listId}
        aria-activedescendant={activeIndex >= 0 ? `${listId}-${activeIndex}` : undefined}
        autoComplete="off"
        placeholder={placeholder}
        value={value}
        onFocus={() => setFocused(true)}
        onChange={(event) => {
          setDismissedValue(null);
          setActiveIndex(-1);
          onChange(event.target.value);
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            setDismissedValue(value);
            setOptions([]);
            setActiveIndex(-1);
          } else if (event.key === "ArrowDown" && options.length) {
            event.preventDefault();
            setActiveIndex((index) => (index + 1) % options.length);
          } else if (event.key === "ArrowUp" && options.length) {
            event.preventDefault();
            setActiveIndex((index) => (index <= 0 ? options.length - 1 : index - 1));
          } else if (event.key === "Enter" && activeIndex >= 0 && options[activeIndex]) {
            event.preventDefault();
            selectOption(options[activeIndex]);
          } else if (event.key === "Tab" && activeIndex >= 0 && options[activeIndex]) {
            selectOption(options[activeIndex]);
          }
        }}
      />
      {isOpen && (loading || searchComplete || options.length > 0 || error) && (
        <div id={listId} className="autocomplete-options" role="listbox" aria-busy={loading}>
          {loading && <div className="autocomplete-state" role="status">Searching…</div>}
          {!loading && error && <div className="autocomplete-state error" role="alert">{error}</div>}
          {!loading && !error && options.map((option, index) => (
            <button
              id={`${listId}-${index}`}
              ref={(node) => { optionRefs.current[index] = node; }}
              type="button"
              role="option"
              aria-selected={activeIndex === index}
              className={`autocomplete-option ${optionClassName} ${activeIndex === index ? "active" : ""}`.trim()}
              key={getKey(option)}
              onMouseDown={(event) => event.preventDefault()}
              onMouseEnter={() => setActiveIndex(index)}
              onClick={() => selectOption(option)}
            >
              {renderOption(option, value)}
            </button>
          ))}
          {!loading && !error && options.length === 0 && (
            <div className="autocomplete-state">No matching records</div>
          )}
        </div>
      )}
    </div>
  );
}
