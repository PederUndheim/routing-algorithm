import { useEffect, useRef } from "react";
import { NO_FILTERS, isFiltered, type Filters, type Status } from "./filters";
import { KAST_CLASSES, KAST_COLOUR, KAST_LABEL, type CorridorInfo, type Feedback, type KastClass } from "./types";

type Props = {
  /** Every corridor in the user's regions. */
  all: CorridorInfo[];
  shown: CorridorInfo[];
  feedback: Record<number, Feedback>;
  currentId: number | null;
  filters: Filters;
  onFilters: (f: Filters) => void;
  onPick: (id: number) => void;
};

const STATUS: [Status, string][] = [["all", "Alle"], ["class", "Endret klasse"], ["note", "Kommentar"]];

export function CorridorList({ all, shown, feedback, currentId, filters, onFilters, onPick }: Props) {
  const regions = [...new Set(all.map((c) => c.region))];
  const set = (patch: Partial<Filters>) => onFilters({ ...filters, ...patch });
  const current = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    current.current?.scrollIntoView({ block: "center" });
  }, []);

  return (
    <div className="list-panel">
      <div className="filters">
        <div className="filter-selects">
          {regions.length > 1 && (
            <select value={filters.region ?? ""} onChange={(e) => set({ region: e.target.value || null })}>
              <option value="">Alle mine regioner</option>
              {regions.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          )}
          <select value={filters.kast ?? ""} onChange={(e) => set({ kast: (e.target.value || null) as KastClass | null })}>
            <option value="">Alle klasser</option>
            {KAST_CLASSES.map((k) => <option key={k} value={k}>{KAST_LABEL[k]}</option>)}
          </select>
        </div>
        <div className="seg">
          {STATUS.map(([v, label]) => (
            <button key={v} className={filters.status === v ? "on" : ""} onClick={() => set({ status: v })}>{label}</button>
          ))}
        </div>
        <div className="list-count">
          <span>Viser {shown.length} av {all.length}</span>
          {isFiltered(filters) && <button className="link" onClick={() => onFilters(NO_FILTERS)}>Nullstill filter</button>}
        </div>
      </div>
      <div className="rows">
        {shown.map((c) => {
          const f = feedback[c.id];
          const note = f?.note.trim() ?? "";
          return (
            <button key={c.id} ref={c.id === currentId ? current : undefined}
                    className={`row ${c.id === currentId ? "current" : ""}`} onClick={() => onPick(c.id)}>
              <span className="row-id">{c.id}</span>
              <span className="row-body">
                <span className="row-top">
                  <span className="row-region">{c.region}</span>
                  <span className="row-classes">
                    <span className={`pill ${f?.kast ? "was" : ""}`} style={{ ["--kast" as string]: KAST_COLOUR[c.kast] }}>
                      {KAST_LABEL[c.kast]}
                    </span>
                    {f?.kast && <>
                      <span className="arrow">→</span>
                      <span className="pill" style={{ ["--kast" as string]: KAST_COLOUR[f.kast] }}>{KAST_LABEL[f.kast]}</span>
                    </>}
                  </span>
                </span>
                {note && <span className="row-tags"><span className="row-note">{note}</span></span>}
              </span>
            </button>
          );
        })}
        {!shown.length && <div className="empty">Ingen korridorer passer filteret.</div>}
      </div>
    </div>
  );
}
