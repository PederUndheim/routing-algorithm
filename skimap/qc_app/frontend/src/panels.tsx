import type { ReactNode } from "react";
import { CloseIcon } from "./icons";
import { KAST_MODELS, type KastModel } from "./kastModels";
import { BASEMAPS, STEEPNESS, TRACKS_THUMB, type BasemapId, type SteepnessId } from "./layers";
import { KAST_CLASSES, KAST_COLOUR, KAST_NAME, KAST_NUMBER, type KastClass } from "./types";

export const Section = ({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) => (
  <section className="section">
    <div className="section-head">
      <h2>{title}</h2>
      {aside}
    </div>
    {children}
  </section>
);

// --- map layers (as in the validation app) -----------------------------------

const LayerCard = ({ label, thumb, on, onClick }: {
  label: string; thumb: string; on: boolean; onClick: () => void;
}) => (
  <button className={`layer ${on ? "on" : ""}`} onClick={onClick} aria-pressed={on}
          style={{ backgroundImage: `url(${thumb})` }}>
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
  /** Folded to its title (the list view), with a button to unfold it. */
  folded?: boolean;
  onFold?: (folded: boolean) => void;
};

export function LayerPanel(p: LayerProps) {
  const steep = (id: SteepnessId) => (
    <LayerCard label={STEEPNESS[id].label} thumb={STEEPNESS[id].thumb} on={p.steepness === id}
               onClick={() => p.onSteepness(p.steepness === id ? null : id)} />
  );
  const fold = p.onFold && (
    <span className="section-links">
      <button className="mini-btn" onClick={() => p.onFold!(!p.folded)}>{p.folded ? "Vis" : "Skjul"}</button>
    </span>
  );
  if (p.folded) return <Section title="Kartlag" aside={fold}>{null}</Section>;
  return (
    <Section title="Kartlag" aside={fold}>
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
               onChange={(e) => p.onOpacity(Number(e.target.value))}
               onPointerUp={(e) => e.currentTarget.blur()} />
        <span className="slider-value">{Math.round(p.opacity * 100)} %</span>
      </label>
    </Section>
  );
}

// --- KAST: the map's class, and the user's suggestion ---------------------------

/** Four boxes, one per main class. Read-only: the chosen one filled, the
 *  others faded. Clickable: the same boxes, empty until picked. */
function ClassRow({ chosen, onPick }: { chosen: KastClass | null; onPick?: (k: KastClass) => void }) {
  return (
    <div className={`class-row ${onPick ? "" : "readonly"}`}>
      {KAST_CLASSES.map((k) => {
        const picked = chosen === k;
        return onPick
          ? <button key={k} className={`class-box ${picked ? "picked" : ""}`}
                    style={{ ["--kast" as string]: KAST_COLOUR[k] }} aria-pressed={picked} onClick={() => onPick(k)}>
              <span className="class-name">{KAST_NAME[k]}</span><span className="class-no">{KAST_NUMBER[k]}</span>
            </button>
          : <div key={k} className={`class-box ${picked ? "picked" : ""}`} style={{ ["--kast" as string]: KAST_COLOUR[k] }}
                 aria-current={picked}>
              <span className="class-name">{KAST_NAME[k]}</span><span className="class-no">{KAST_NUMBER[k]}</span>
            </div>;
      })}
    </div>
  );
}

export function MapClassPanel({ kast, onShowModel }: { kast: KastClass; onShowModel: (m: KastModel) => void }) {
  const aside = (
    <span className="section-links">
      {KAST_MODELS.map((m) => (
        <button key={m.id} className="mini-btn" onClick={() => onShowModel(m)}>{m.label}</button>
      ))}
    </span>
  );
  return (
    <Section title="KAST-klasse" aside={aside}>
      <ClassRow chosen={kast} />
    </Section>
  );
}

type SuggestProps = {
  chosen: KastClass | null;
  onPick: (k: KastClass | null) => void;
  /** Shown under the boxes, e.g. after picking the map's own class. */
  error: string | null;
};

export function SuggestPanel({ chosen, onPick, error }: SuggestProps) {
  const aside = (
    <span className="section-links">
      <button className="mini-btn" onClick={() => onPick(null)}
              style={{ visibility: chosen ? "visible" : "hidden" }}>Nullstill</button>
    </span>
  );
  return (
    <Section title="Foreslått endring av KAST-klasse" aside={aside}>
      <ClassRow chosen={chosen} onPick={(k) => onPick(chosen === k ? null : k)} />
      {error && <p className="field-error">{error}</p>}
    </Section>
  );
}

export function CommentPanel({ note, onNote, onDone }: { note: string; onNote: (t: string) => void; onDone: () => void }) {
  return (
    <Section title="Kommentar">
      <textarea className="common" value={note} rows={4} maxLength={4000}
                placeholder="Om klassen, eller noe annet ved korridoren …"
                onChange={(e) => onNote(e.target.value)} onBlur={onDone} />
    </Section>
  );
}

// --- shortcuts -------------------------------------------------------------

const SHORTCUTS: [string, string][] = [
  ["← →", "Forrige / neste korridor"],
  ["Space", "Vis / skjul spordata"],
];

export function ShortcutHelp({ onClose }: { onClose: () => void }) {
  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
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

// --- KAST models -------------------------------------------------------------

export function ModelImage({ model, onClose }: { model: KastModel; onClose: () => void }) {
  return (
    <div className="modal-back" onClick={onClose}>
      <figure className="model-modal" onClick={(e) => e.stopPropagation()}>
        <figcaption>
          <h2>KAST – {model.label.toLowerCase()}</h2>
          <button className="tool-btn" title="Lukk (Esc)" onClick={onClose}><CloseIcon /></button>
        </figcaption>
        <img src={model.image} alt={`KAST ${model.label}`} />
      </figure>
    </div>
  );
}
