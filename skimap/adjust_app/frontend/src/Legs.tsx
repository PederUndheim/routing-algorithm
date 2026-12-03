import { CheckIcon } from "./icons";
import { choose } from "./choice";
import { Section, WidthLine } from "./panels";
import {
  ACTION_LABEL, ATTENTION_LABEL, type Leg, type LegOwn, type Merged, type Next, type Row, type Session,
  type WidthStep,
} from "./types";

const STATUS_LABEL: Record<Leg["status"], string> = {
  uendret: "uendret", flyttet: "endret i ArcGIS", ny: "ny tur", mangler: "finnes ikke",
};

type Props = {
  cid: number;
  next: Next;
  row: Row;
  session: Session;
  /** The one leg shown alone in the lower pane, or null for all. */
  focus: number | null;
  onFocus: (fid: number | null) => void;
  onLeg: (fid: number, patch: Partial<LegOwn>) => void;
  onDone: (done: boolean) => void;
  /** The corridor merged from its legs as saved, with the checks; null while
   *  asked for, or when the corridor is not merged (one leg, nothing chosen). */
  merged: Merged | null;
};

/** The width line for one leg: a width over 20 % routed for this tour and
 *  model counts as there, not "made in the next routing". */
const legSteps = (steps: WidthStep[], leg: Leg, model: string | null): WidthStep[] =>
  steps.map((s) => (s.source === "routing" && model && leg.wide?.[model]?.includes(s.pct) ? { ...s, source: "disk" } : s));

const km2 = (v: number) => `${v.toFixed(2).replace(".", ",")} km²`;

/** Round 2: the tours the corridor is built from, each with its own model and
 *  width. A leg without its own takes the corridor's (Bredde / Modell below),
 *  else what it has now; a re-routed tour has no "now" and needs a model. */
export function LegsPanel({ cid, next, row, session, focus, onFocus, onLeg, onDone, merged }: Props) {
  const label = (name: string) => session.models.find((m) => m.name === name)?.label ?? name;
  const rebuilt = next.action === "reroute" || next.action === "split";
  return (
    <Section title={`Legger · ${ACTION_LABEL[next.action]}`}
             aside={next.attention && <span className={`state att ${next.attention}`}>{ATTENTION_LABEL[next.attention]}</span>}>
      {next.warnings.length > 0 && (
        <ul className="warn">{next.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
      )}
      {next.groups.map((g) => (
        <div key={g.n} className={`leg-group ${next.action === "split" ? "split" : ""}`}>
          {next.action === "split" && (
            <div className="leg-group-head">
              Tur {g.n} · {g.id ? <>beholder ID <b>{g.id}</b></> : "får ny ID"}
            </div>
          )}
          {g.legs.map((leg) => {
            const c = choose(row, leg);
            const own = row.legs?.[String(leg.fid)];
            const fallback = c.modelFrom === "korridor" ? "korridorens" : c.modelFrom === "nå" ? "nå" : null;
            return (
              <div key={leg.fid} className={`leg ${focus === leg.fid ? "focus" : ""} ${c.model ? "" : "missing"}`}>
                <div className="leg-head">
                  <button className="leg-fid" title={focus === leg.fid ? "Vis alle legger" : "Vis bare denne i nedre kart"}
                          onClick={() => onFocus(focus === leg.fid ? null : leg.fid)}>
                    Tur {leg.fid}
                  </button>
                  <span className={`tag leg-status ${leg.status}`}>{STATUS_LABEL[leg.status]}</span>
                  {leg.models.length === 0 ? (
                    <span className="leg-unrouted">ikke rutet ennå</span>
                  ) : (
                    <select className={`model-select small ${own?.model ? "set" : ""} ${c.model ? "" : "missing"}`}
                            value={own?.model ?? ""}
                            onChange={(e) => onLeg(leg.fid, { model: e.target.value || null })}>
                      <option value="">{c.model && fallback ? `${label(c.model)} (${fallback})` : "Velg modell …"}</option>
                      {leg.models.map((m) => <option key={m} value={m}>{label(m)}{m === leg.now?.model ? "  (nå)" : ""}</option>)}
                    </select>
                  )}
                </div>
                <WidthLine small steps={legSteps(session.widths, leg, c.model)} now={leg.now?.width ?? null} chosen={own?.width ?? null}
                           shown={c.width} onPick={(width) => onLeg(leg.fid, { width })} />
              </div>
            );
          })}
        </div>
      ))}
      {next.changed.length > 0 && (
        <ul className="warn">
          <li>Tur {next.changed.join(", ")} er endret i ArcGIS etter at leggene ble satt ferdige – se over og trykk «Leggene er ferdige» igjen.</li>
        </ul>
      )}
      {merged && (
        <div className="merged">
          {merged.groups.map((g) => (
            <div key={g.n} className={`merged-group ${g.ok ? "ok" : "bad"}`}>
              <div className="merged-head">
                {g.ok ? <CheckIcon size={14} /> : <span className="merged-bang">!</span>}
                Sammenslått{merged.groups.length > 1 ? ` – tur ${g.n} (${g.provisional ? `ny ID ${g.id}` : `ID ${g.id}`})` : ""}
                {g.areaKm2 != null && (
                  <span className="merged-area">{km2(g.areaKm2)}{g.beforeKm2 != null && ` · nå ${km2(g.beforeKm2)}`}</span>
                )}
              </div>
              {g.ok
                ? <p className="merged-note">Én sammenhengende korridor{g.junctions?.length ? `, ${g.junctions.length} skjøt${g.junctions.length > 1 ? "er" : ""} uten flaskehals` : ""}.</p>
                : <ul className="merged-problems">{g.problems.map((p) => <li key={p}>{p}</li>)}</ul>}
            </div>
          ))}
        </div>
      )}
      {next.action === "remove" && <p className="lead small">Korridor {cid} slettes – ID-en blir et hull og brukes aldri igjen.</p>}
      {rebuilt && (
        <button className={`nochange-btn legs-done ${row.legsDone && !next.changed.length ? "on" : ""}`}
                aria-pressed={row.legsDone && !next.changed.length}
                onClick={() => onDone(next.changed.length ? true : !row.legsDone)}>
          {row.legsDone && !next.changed.length && <CheckIcon size={16} />}
          {next.changed.length ? "Leggene er ferdige igjen" : "Leggene er ferdige"}
        </button>
      )}
    </Section>
  );
}
