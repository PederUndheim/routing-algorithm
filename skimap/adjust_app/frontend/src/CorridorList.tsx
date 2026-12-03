import { useEffect, useRef } from "react";
import type { RouteRun } from "./api";
import { ACTION_LABEL, ATTENTION_LABEL, EDITS, EDIT_LABEL, KAST_LABEL, SUB_MARK, editIds, hasFix, isDone, type CorridorRow, type Meeting, type Row, type Session } from "./types";

export type Scope = "neste" | "konsensus" | "ekspert" | "innspill" | "alle";
export type StatusFilter = "alle" | "todo" | "done" | "none" | "width" | "fixed"
  | "arbeid" | "ruting" | "velg" | "sjekk" | "advarsel" | "klar" | "reroute" | "split" | "remove" | "update"
  | "merknad" | "legger";
export type Filters = { meeting: string | null; scope: Scope; status: StatusFilter; region: string | null };
// 30 Nov meeting, round 1 (bump FILTER_KEY in App.tsx when this changes).
export const DEFAULT_FILTERS: Filters = { meeting: "m20261130", scope: "konsensus", status: "todo", region: null };

const SCOPES: [Scope, string][] = [
  ["neste", "Neste runde"], ["konsensus", "Arbeid fra konsensus"], ["ekspert", "Bare ekspertmerknad"],
  ["innspill", "Alle med innspill"], ["alle", "Alle"],
];
const STATUSES: [StatusFilter, string][] = [
  ["alle", "Alle"], ["todo", "Ikke gjort"], ["done", "Gjort"], ["none", "Ingen endring"],
  ["width", "Ny bredde/modell"], ["fixed", "Fikset i ArcGIS"],
];
/** Round 2: what still needs work, then what the corridor becomes. */
const NEXT_STATUSES: [StatusFilter, string][] = [
  ["arbeid", "Trenger arbeid"], ["ruting", "Venter på ruting"], ["velg", "Velg modell"], ["sjekk", "Sjekk leggene"],
  ["advarsel", "Advarsel"], ["merknad", "Sammenslått med merknad"], ["klar", "Klar"], ["alle", "Alle"],
  ["legger", "Satt sammen av legger"],
  ["reroute", "Rutes på nytt"], ["split", "Deles"], ["remove", "Slettes"], ["update", "Bredde/modell/klasse"],
];

export function inScope(c: CorridorRow, f: Filters): boolean {
  if (f.region && c.region !== f.region) return false;
  // Round 2 is every corridor that changes, from either meeting or none, and
  // any other whose tours were edited in ArcGIS.
  if (f.scope === "neste") return c.next.action !== "keep" || c.next.attention !== null;
  if (f.meeting && c.meeting !== f.meeting) return false;
  switch (f.scope) {
    case "konsensus": return c.kind === "konsensus";
    case "ekspert": return c.kind === "ekspert";
    case "innspill": return c.kind !== null;
    default: return true;
  }
}

export function matches(c: CorridorRow, row: Row | null, f: Filters): boolean {
  if (!inScope(c, f)) return false;
  switch (f.status) {
    case "arbeid": return c.next.attention !== null;
    case "ruting": case "velg": case "sjekk": case "advarsel": return c.next.attention === f.status;
    case "klar": return c.next.attention === null;
    case "merknad": return !!c.merged && !c.merged.ok;
    case "legger": return !!c.merged;
    case "reroute": case "split": case "remove": case "update": return c.next.action === f.status;
    case "todo": return !isDone(row);
    case "done": return isDone(row);
    case "none": return !!row?.noChange;
    case "width": return !!row && (row.width !== null || !!row.model);
    case "fixed": return hasFix(row);
    default: return true;
  }
}

type Props = {
  session: Session;
  shown: CorridorRow[];
  rows: Record<number, Row | null>;
  currentId: number | null;
  filters: Filters;
  onFilters: (f: Filters) => void;
  onPick: (id: number) => void;
  /** Read the models' routes again (after routing). */
  onReload: () => void;
  /** Fetch the consensus and validation from the live apps. */
  onRefresh: () => void;
  /** Rut på nytt (route_all.sh) and how far it has come. */
  routeRun: RouteRun | null;
  onRoute: () => void;
};

/** "konsensus_20261123_112818.json" -> "23.11 kl. 11:28". */
export const backupTime = (name: string | null) => {
  const m = name?.match(/_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})/);
  return m ? `${m[3]}.${m[2]} kl. ${m[4]}:${m[5]}` : "–";
};

export function CorridorList({ session, shown, rows, currentId, filters, onFilters, onPick, onReload, onRefresh, routeRun, onRoute }: Props) {
  const neste = filters.scope === "neste";
  const set = (patch: Partial<Filters>) => onFilters({ ...filters, ...patch });
  const regions = [...new Set(session.corridors.filter((c) => !filters.meeting || c.meeting === filters.meeting).map((c) => c.region))];
  const current = useRef<HTMLButtonElement>(null);
  const width = (pct: number) => session.widths.find((w) => w.pct === pct)?.label ?? `${pct} %`;
  const model = (name: string) => session.models.find((m) => m.name === name)?.label ?? name;

  useEffect(() => {
    current.current?.scrollIntoView?.({ block: "center" });
  }, []);

  return (
    <div className="list-panel">
      <div className="filters">
        <div className="filter-row">
          <select value={filters.meeting ?? ""} onChange={(e) => set({ meeting: e.target.value || null, region: null })}>
            <option value="">Begge møtene</option>
            {session.meetings.map((m: Meeting) => <option key={m.id} value={m.id}>{m.label}</option>)}
          </select>
          <select value={filters.region ?? ""} onChange={(e) => set({ region: e.target.value || null })}>
            <option value="">Alle regioner</option>
            {regions.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
        </div>
        <div className="seg">
          {SCOPES.map(([v, label]) => (
            <button key={v} className={filters.scope === v ? "on" : ""}
                    onClick={() => set({ scope: v, status: v === "neste" ? "arbeid" : "alle" })}>{label}</button>
          ))}
        </div>
        <div className="seg small">
          {(neste ? NEXT_STATUSES : STATUSES).map(([v, label]) => (
            <button key={v} className={filters.status === v ? "on" : ""} onClick={() => set({ status: v })}>{label}</button>
          ))}
        </div>
        <div className="list-count">
          <span>Viser {shown.length}</span>
          {neste && (
            <span className="list-actions">
              <button className="mini-btn" onClick={onReload} title="Etter en endring i ArcGIS eller ruting: les inn tours.gpkg og rutene på nytt">Les inn turer og ruter</button>
              <button className="mini-btn" onClick={onRoute} disabled={routeRun?.running}
                      title="Lagre tours.gpkg i ArcGIS først. Ruter turer som er nye eller flyttet (route_all.sh: alle modeller, vei-modellene for sine korridorer, brede bånd, sammenslåing, sluttsett) og leser inn når det er ferdig. 1–15 min.">
                Rut på nytt
              </button>
            </span>
          )}
        </div>
        {neste && routeRun?.running && (
          <p className="route-run">Ruter … <span>{routeRun.step ?? ""}</span></p>
        )}
        <div className="data-age">
          <span>Konsensus {backupTime(session.sources.consensus)} · validering {backupTime(session.sources.validation)}</span>
          <button className="mini-btn" onClick={onRefresh}
                  title={session.freshMissing.length
                    ? `Mangler innstillinger: ${session.freshMissing.join(", ")} – se adjust_app/README.md`
                    : "Hent konsensus og validering fra de levende appene"}>Hent ferske data</button>
        </div>
        {neste && session.orphans.length > 0 && (
          <p className="orphans">Turer uten korridor: <b>{session.orphans.join(", ")}</b></p>
        )}
      </div>
      <div className="rows">
        {shown.map((c) => {
          const row = rows[c.id] ?? null;
          const k = c.consensus;
          const done = isDone(row);
          return (
            <button key={c.id} ref={c.id === currentId ? current : undefined}
                    className={`row ${c.id === currentId ? "current" : ""} ${done ? "done" : ""}`} onClick={() => onPick(c.id)}>
              <span className="row-id">{c.id}</span>
              <span className="row-body">
                <span className="row-top">
                  <span className="row-region">{c.region}</span>
                  {neste ? (c.next.attention
                    ? <span className={`state att ${c.next.attention}`}>{ATTENTION_LABEL[c.next.attention]}</span>
                    : <span className="state plan">Klar</span>)
                    : row?.noChange ? <span className="state none">Ingen endring</span>
                    : done ? <span className="state plan">Gjort</span>
                      : <span className="state todo">Ikke gjort</span>}
                </span>
                <span className="row-tags">
                  {neste && <span className={`tag action ${c.next.action}`}>{ACTION_LABEL[c.next.action]}</span>}
                  {neste && c.merged && (c.merged.ok
                    ? <span className="tag agreed">✓ Sammenslått</span>
                    : <span className="tag problem" title={c.merged.problems.join(" · ")}>! Sammenslått: {c.merged.problems.length} merknad{c.merged.problems.length > 1 ? "er" : ""}</span>)}
                  {row?.kast && <span className="tag size">Klasse {KAST_LABEL[row.kast]}{SUB_MARK[row.sub]}</span>}
                  {row && row.width !== null && <span className="tag size">Bredde {width(row.width)}</span>}
                  {row?.model && <span className="tag size">{model(row.model)}</span>}
                  {row && EDITS.filter((e) => row[e]).map((e) => {
                    const ids = e === "remove" ? "" : editIds(row, e);
                    return <span key={e} className={`tag ${e === "remove" ? "problem" : "agreed"}`}>✓ {EDIT_LABEL[e]}{ids && ` (${ids})`}</span>;
                  })}
                  {!done && (
                    <>
                      {(k.size !== 0 || k.sizeSplit) && <span className="tag hint">{k.sizeSplit ? "Mindre/større" : k.size < 0 ? "Mindre" : "Større"}</span>}
                      {k.midpoint && <span className="tag hint">Mellompunkt</span>}
                      {k.endpoint && <span className="tag hint">Sluttpunkt</span>}
                      {k.split && <span className="tag hint">To turer</span>}
                      {k.other && <span className="tag hint">Annet</span>}
                      {k.remove && <span className="tag hint">Slett</span>}
                      {k.hasNote && <span className="tag hint">Kommentar</span>}
                      {c.kind === "ekspert" && <span className="tag hint">Ekspertmerknad</span>}
                    </>
                  )}
                  {row?.note.trim() && <span className="row-note">{row.note.trim()}</span>}
                </span>
              </span>
            </button>
          );
        })}
        {!shown.length && <div className="empty">Ingen korridorer passer filteret.</div>}
      </div>
    </div>
  );
}
