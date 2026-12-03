import type { ReactNode } from "react";
import {
  CheckIcon, EndpointIcon, MidpointIcon, OtherIcon, SplitIcon, TrashIcon, TrimIcon,
} from "./icons";
import { BASEMAPS, STEEPNESS, TRACKS_THUMB, type BasemapId, type SteepnessId } from "./layers";
import {
  EDIT_LABEL, EDIT_TOURS, KAST_COLOUR, KAST_LABEL, type CorridorDetail, type Edit, type KastClass, type Row,
  type RowPatch, type Step, type WidthStep,
} from "./types";

const KAST_CLASSES: KastClass[] = ["green", "blue", "red", "black"];
const SUB_LABEL: Record<Step, string> = { [-1]: "−", 0: "0", 1: "+" };

export const Section = ({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) => (
  <section className="section">
    <div className="section-head">
      <h2>{title}</h2>
      {aside}
    </div>
    {children}
  </section>
);

// --- map layers, as in the validation and consensus apps -----------------------

const LayerCard = ({ label, thumb, on, onClick }: { label: string; thumb: string; on: boolean; onClick: () => void }) => (
  <button className={`layer ${on ? "on" : ""}`} onClick={onClick} aria-pressed={on} style={{ backgroundImage: `url(${thumb})` }}>
    <span className="layer-label">{label}</span>
  </button>
);

type LayerProps = {
  basemap: BasemapId;
  steepness: SteepnessId | null;
  tracks: boolean;
  opacity: number;
  onBasemap: (b: BasemapId) => void;
  onSteepness: (s: SteepnessId | null) => void;
  onTracks: (on: boolean) => void;
  onOpacity: (o: number) => void;
};

export function LayerPanel(p: LayerProps) {
  const steep = (id: SteepnessId) => (
    <LayerCard label={STEEPNESS[id].label} thumb={STEEPNESS[id].thumb} on={p.steepness === id}
               onClick={() => p.onSteepness(p.steepness === id ? null : id)} />
  );
  return (
    <Section title="Kart">
      <div className="layer-row">
        {(Object.keys(BASEMAPS) as BasemapId[]).map((id) => (
          <LayerCard key={id} label={BASEMAPS[id].label} thumb={BASEMAPS[id].thumb}
                     on={p.basemap === id} onClick={() => p.onBasemap(id)} />
        ))}
      </div>
      <div className="layer-row">
        {steep("bratthet")}
        {steep("bratthet_utlop")}
        <LayerCard label="Spordata" thumb={TRACKS_THUMB} on={p.tracks} onClick={() => p.onTracks(!p.tracks)} />
      </div>
      <label className="slider">
        <span>Bratthet</span>
        <input type="range" min={0.1} max={1} step={0.05} value={p.opacity}
               onChange={(e) => p.onOpacity(Number(e.target.value))} onPointerUp={(e) => e.currentTarget.blur()} />
        <span className="slider-value">{Math.round(p.opacity * 100)} %</span>
      </label>
    </Section>
  );
}

// --- width: one line of steps -----------------------------------------------------

const SOURCE_NOTE: Record<WidthStep["source"], string> = {
  disk: "",
  cut: "skåret ut fra standardbåndet",
  routing: "finnes ikke ennå – lages i neste ruting",
};

type WidthProps = {
  steps: WidthStep[];
  /** The width the corridor has now (the first tour's). */
  now: number | null;
  chosen: number | null;
  onPick: (pct: number | null) => void;
};

/** Narrow to the left. A dot per step: filled when chosen, ringed where the
 *  corridor is now, hollow where only routing can make it. */
export function WidthPanel({ steps, now, chosen, onPick }: WidthProps) {
  const picked = steps.find((s) => s.pct === chosen);
  return (
    <Section title="Bredde" aside={chosen !== null && <button className="mini-btn" onClick={() => onPick(null)}>Nullstill</button>}>
      <WidthLine steps={steps} now={now} chosen={chosen} onPick={onPick} />
      <p className="width-readout">
        {picked
          ? <>Valgt <b>{picked.label}</b>{SOURCE_NOTE[picked.source] && <> – {SOURCE_NOTE[picked.source]}</>}</>
          : <>Nå {steps.find((s) => s.pct === now)?.label ?? "–"} · slakk i prosent av turens kostnad</>}
      </p>
    </Section>
  );
}

/** The line of width steps alone. `shown` marks a width in use that is not
 *  chosen here (a leg's from the corridor), faint. */
export function WidthLine({ steps, now, chosen, shown = null, small = false, onPick }: WidthProps & { shown?: number | null; small?: boolean }) {
  return (
    <div className={`width-line ${small ? "small" : ""}`}>
      <div className="width-track" />
      {steps.map((s) => (
        <button key={s.pct}
                className={`wstep ${s.source} ${s.pct === chosen ? "picked" : ""} ${chosen === null && s.pct === shown ? "shown" : ""} ${s.pct === now ? "now" : ""}`}
                title={`${s.label}${SOURCE_NOTE[s.source] ? ` – ${SOURCE_NOTE[s.source]}` : ""}`}
                onClick={() => onPick(s.pct === chosen ? null : s.pct)}>
          <span className="dot" />
          <span className="wlabel">{s.label.replace(" %", "")}</span>
          <span className="wnow">{s.pct === now ? "nå" : ""}</span>
        </button>
      ))}
    </div>
  );
}

// --- model ------------------------------------------------------------------------

type ModelProps = {
  models: { name: string; label: string }[];
  detail: CorridorDetail;
  chosen: string | null;
  onPick: (m: string | null) => void;
};

/** Another model's band, for the final routing; only models every tour has. */
export function ModelPanel({ models, detail, chosen, onPick }: ModelProps) {
  const current = detail.parts[0]?.model;
  const offered = models.filter((m) => detail.parts.every((p) => p.models.includes(m.name)));
  return (
    <Section title="Modell" aside={chosen && <button className="mini-btn" onClick={() => onPick(null)}>Nullstill</button>}>
      <select className={`model-select ${chosen ? "set" : ""}`} value={chosen ?? current ?? ""}
              onChange={(e) => onPick(e.target.value === current ? null : e.target.value)}>
        {offered.map((m) => (
          <option key={m.name} value={m.name}>{m.label}{m.name === current ? "  (nå)" : ""}</option>
        ))}
      </select>
    </Section>
  );
}

// --- fixed in ArcGIS --------------------------------------------------------------

const EDIT_ICON: Record<Edit, ReactNode> = {
  midpoint: <MidpointIcon />, endpoint: <EndpointIcon />, trim: <TrimIcon />,
  split: <SplitIcon />, other: <OtherIcon />, remove: <TrashIcon />,
};
const TOURS_PLACEHOLDER: Record<Exclude<Edit, "remove" | "split">, string> = {
  midpoint: "Begge turene, f.eks. 1430, 1431",
  endpoint: "Ny tur-ID, om den fikk en",
  trim: "Ny tur-ID, om den fikk en",
  other: "Nye tur-ID-er, om noen",
};

type EditProps = {
  row: Row;
  detail: CorridorDetail;
  onSet: (patch: RowPatch) => void;
  onText: (patch: RowPatch) => void;
  onTextDone: () => void;
};

/** What was fixed in tours.gpkg, and the tour ids it gave. */
export function EditPanel({ row, detail, onSet, onText, onTextDone }: EditProps) {
  const button = (e: Edit) => (
    <button key={e} className={`todo-btn ${e} ${row[e] ? "on" : ""}`} aria-pressed={row[e]} onClick={() => onSet({ [e]: !row[e] })}>
      {row[e] ? <CheckIcon size={18} /> : EDIT_ICON[e]}<span>{EDIT_LABEL[e]}</span>
    </button>
  );
  const c = detail.consensus;
  const showSplit = row.split || c.split || !!row.split1Tours.trim() || !!row.split2Tours.trim();
  const fields = (e: Exclude<Edit, "remove" | "split">) => {
    const key = EDIT_TOURS[e];
    if (!row[e] && !row[key].trim() && !(e === "other" && row.otherWhat.trim())) return null;
    return (
      <div key={e} className="task-field">
        <span>{EDIT_LABEL[e]} – fikset</span>
        {e === "other" && (
          <textarea className="todo-text" value={row.otherWhat} rows={2} maxLength={4000} placeholder="Hva ble gjort?"
                    onChange={(ev) => onText({ otherWhat: ev.target.value })} onBlur={onTextDone} />
        )}
        <input className="tour-ids" value={row[key]} maxLength={200} placeholder={TOURS_PLACEHOLDER[e]}
               onChange={(ev) => onText({ [key]: ev.target.value })} onBlur={onTextDone} />
      </div>
    );
  };
  return (
    <Section title="Fikset i ArcGIS">
      <p className="tours-now">
        {detail.parts.length > 1 ? "Turer" : "Tur"} nå: <b>{detail.parts.map((p) => p.fid).join(", ")}</b>
      </p>
      <div className="todo-btns">{(["midpoint", "endpoint", "trim"] as Edit[]).map(button)}</div>
      <div className="todo-btns">{(["split", "other", "remove"] as Edit[]).map(button)}</div>
      {(["midpoint", "endpoint", "trim"] as const).map(fields)}
      {showSplit && (
        <div className="task-field">
          <span>{EDIT_LABEL.split} – {row.split ? "fikset" : "fra konsensus, ikke fikset ennå"}</span>
          <div className="tours">
            <SplitTour n={1} row={row} detail={detail} onSet={onSet} onText={onText} onTextDone={onTextDone} />
            <SplitTour n={2} row={row} detail={detail} onSet={onSet} onText={onText} onTextDone={onTextDone} />
          </div>
        </div>
      )}
      {fields("other")}
    </Section>
  );
}

type ClassProps = {
  /** The consensus's class, or null when it has none. */
  consensus: KastClass | null; consensusSub: Step;
  /** The class set here, or null to let the consensus's stand. */
  own: KastClass | null; ownSub: Step;
  /** Set a class here, or null to go back to the consensus's. */
  onPick: (kast: KastClass | null, sub: Step) => void;
  small?: boolean; title?: string;
};

/** The twelve class steps. The consensus's class is hatched; one set here is
 *  solid. Clicking the consensus's, or the one set here again, goes back to
 *  the consensus. */
function ClassPicker({ consensus, consensusSub, own, ownSub, onPick, small = false, title = "" }: ClassProps) {
  const kast = own ?? consensus;
  const sub = own ? ownSub : consensusSub;
  return (
    <div className={`kast-row ${small ? "small" : ""}`}>
      {KAST_CLASSES.map((k) => (
        <div key={k} className={`kast ${kast === k ? "chosen" : ""}`} style={{ ["--kast" as string]: KAST_COLOUR[k] }}>
          {([-1, 0, 1] as Step[]).map((s) => {
            const picked = kast === k && sub === s;
            const isConsensus = consensus === k && consensusSub === s;
            return (
              <button key={s} className={`kast-seg ${picked ? "picked" : ""} ${picked && !own ? "auto" : ""}`}
                      aria-pressed={picked} title={`${title}${KAST_LABEL[k]} ${SUB_LABEL[s]}${isConsensus ? " (konsensus)" : ""}`}
                      onClick={() => onPick((picked && own) || isConsensus ? null : k, (picked && own) || isConsensus ? 0 : s)}>
                {SUB_LABEL[s]}
              </button>
            );
          })}
        </div>
      ))}
    </div>
  );
}

const classSource = (own: KastClass | null, consensus: KastClass | null) =>
  own ? "satt her" : consensus ? "fra konsensus" : "ingen klasse i konsensus";

/** The corridor's KAST class: the consensus's unless another is set here. */
export function ClassPanel({ row, detail, onSet }: { row: Row; detail: CorridorDetail; onSet: (patch: RowPatch) => void }) {
  const c = detail.consensus;
  return (
    <Section title="Klasse" aside={
      <span className={`tour-source ${row.kast ? "own" : ""}`}>
        {classSource(row.kast, c.kast)}
        {row.kast && <button className="mini-btn" onClick={() => onSet({ kast: null, sub: 0 })}>Tilbake til konsensus</button>}
      </span>
    }>
      <ClassPicker consensus={c.kast} consensusSub={c.sub} own={row.kast} ownSub={row.sub}
                   onPick={(kast, sub) => onSet({ kast, sub })} />
    </Section>
  );
}

/** One of a split's two new tours: where the consensus said it goes, its
 *  class (the consensus's, hatched, unless set here) and its new tour ids. */
function SplitTour({ n, row, detail, onSet, onText, onTextDone }: EditProps & { n: 1 | 2 }) {
  const c = detail.consensus;
  const kastKey = n === 1 ? "split1Kast" : "split2Kast";
  const subKey = n === 1 ? "split1Sub" : "split2Sub";
  const toursKey = n === 1 ? "split1Tours" : "split2Tours";
  const where = (n === 1 ? c.split1Where : c.split2Where).trim();
  const fromConsensus = n === 1 ? c.split1Kast : c.split2Kast;
  return (
    <div className="tour">
      <div className="tour-head">
        Tur {n}{where && <span className="tour-where"> · {where}</span>}
        <span className={`tour-source ${row[kastKey] ? "own" : ""}`}>{classSource(row[kastKey], fromConsensus)}</span>
      </div>
      <ClassPicker small title={`Tur ${n}: `} consensus={fromConsensus} consensusSub={n === 1 ? c.split1Sub : c.split2Sub}
                   own={row[kastKey]} ownSub={row[subKey]} onPick={(kast, sub) => onSet({ [kastKey]: kast, [subKey]: sub })} />
      <input className="tour-ids" value={row[toursKey]} maxLength={200}
             placeholder={`Tur-ID for tur ${n}, f.eks. ${n === 1 ? 1432 : 1433}`}
             onChange={(ev) => onText({ [toursKey]: ev.target.value })} onBlur={onTextDone} />
    </div>
  );
}

export function NotePanel({ row, onNote, onTextDone }: { row: Row; onNote: (t: string) => void; onTextDone: () => void }) {
  return (
    <Section title="Notat">
      <textarea className="common" value={row.note} rows={2} maxLength={4000} placeholder="Eget notat …"
                onChange={(e) => onNote(e.target.value)} onBlur={onTextDone} />
    </Section>
  );
}

// --- shortcuts -------------------------------------------------------------------

const SHORTCUTS: [string, string][] = [
  ["← →", "Forrige / neste korridor i listen"],
  ["N", "Ingen endring (av/på)"],
  ["1", "Bare kartet Nå (av/på)"],
  ["2", "Bare kartet Valgt (av/på)"],
  ["F", "Skjul kolonnene til høyre (av/på), Esc lukker"],
  ["Space", "Vis / skjul spordata"],
];

/** The loop after every consensus meeting - the same as adjust_app/README.md. */
const WORKFLOW: [string, string][] = [
  ["Hent ferske data", "Etter møtet: Liste → «Hent ferske data» henter konsensus og validering fra de levende appene."],
  ["1. Gjennomgang", "Liste → «Arbeid fra konsensus», velg møtet. Per korridor: Ingen endring, klasse, bredde, modell – og det du fikser i ArcGIS («Fikset i ArcGIS» med nye tur-ID-er)."],
  ["Rut på nytt", "Lagre tours.gpkg i ArcGIS, så Liste → «Neste runde» → «Rut på nytt». Leser inn selv når den er ferdig. Igjen hver gang du lager nye legger."],
  ["2. Legger", "Liste → «Neste runde» → «Trenger arbeid»: velg modell og bredde per tur, sjekk det sammenslåtte nederst, «Leggene er ferdige»."],
  ["Sjekk", "«Sammenslått med merknad» og «Advarsel» skal være tomme eller bevisste valg."],
  ["Samle", "python-qgis.bat -m adjust_app.final_set → data/adjust/final/: alle korridorene, med turer og innstillinger, klare for sluttbyggingen."],
];

export function ShortcutHelp({ onClose }: { onClose: () => void }) {
  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h2>Arbeidsflyt etter et konsensusmøte</h2>
        <ol className="workflow">
          {WORKFLOW.map(([step, what]) => <li key={step}><b>{step}</b> – {what}</li>)}
        </ol>
        <h2>Hurtigtaster</h2>
        <dl className="shortcuts">
          {SHORTCUTS.map(([k, what]) => (
            <div key={k}>
              <dt>{k.split(" ").map((part) => <kbd key={part}>{part}</kbd>)}</dt>
              <dd>{what}</dd>
            </div>
          ))}
        </dl>
        <button className="primary-btn" onClick={onClose}>Lukk</button>
      </div>
    </div>
  );
}
