import type { ReactNode } from "react";
import { CheckIcon, CloseIcon } from "./icons";
import { BASEMAPS, STEEPNESS, type BasemapId, type SteepnessId } from "./layers";
import {
  CLASS_COLOUR, CLASS_LABEL, SHARES, configKey, configLabel, isChosen, parseKey, reachLabel, reachShort, rimLabel, rimShort,
  type Case, type Choice, type Config, type Picture, type Preset, type Session,
} from "./types";

export const Section = ({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) => (
  <section className="section">
    <div className="section-head">
      <h2>{title}</h2>
      {aside}
    </div>
    {children}
  </section>
);

export const ClassDot = ({ colour }: { colour: keyof typeof CLASS_COLOUR }) => (
  <i className="class-dot" style={{ background: CLASS_COLOUR[colour] }} />
);

// --- map layers, as in the other apps --------------------------------------------

const LayerCard = ({ label, thumb, on, onClick }: { label: string; thumb: string; on: boolean; onClick: () => void }) => (
  <button className={`layer ${on ? "on" : ""}`} onClick={onClick} aria-pressed={on} style={{ backgroundImage: `url(${thumb})` }}>
    <span className="layer-label">{label}</span>
  </button>
);

type LayerProps = {
  basemap: BasemapId;
  steepness: SteepnessId | null;
  steepOpacity: number;
  corridorOpacity: number;
  outlines: boolean;
  onBasemap: (b: BasemapId) => void;
  onSteepness: (s: SteepnessId | null) => void;
  onSteepOpacity: (o: number) => void;
  onCorridorOpacity: (o: number) => void;
  onOutlines: (on: boolean) => void;
};

export function LayerPanel(p: LayerProps) {
  const steep = (id: SteepnessId) => (
    <LayerCard label={STEEPNESS[id].label} thumb={STEEPNESS[id].thumb} on={p.steepness === id}
               onClick={() => p.onSteepness(p.steepness === id ? null : id)} />
  );
  const slider = (label: string, value: number, on: (v: number) => void) => (
    <label className="slider">
      <span className="slider-name">{label}</span>
      <input type="range" min={0.1} max={1} step={0.05} value={value}
             onChange={(e) => on(Number(e.target.value))} onPointerUp={(e) => e.currentTarget.blur()} />
      <span className="slider-value">{Math.round(value * 100)} %</span>
    </label>
  );
  return (
    <Section title="Kart" aside={
      <button className={`mini-btn ${p.outlines ? "strong" : ""}`} onClick={() => p.onOutlines(!p.outlines)}
              title="Tynt omriss av hver korridor slik den ser ut alene – det som er innenfor uten farge er tatt bort (L)">
        {p.outlines ? "Skjul omriss" : "Vis omriss"}
      </button>
    }>
      <div className="layer-row">
        {(Object.keys(BASEMAPS) as BasemapId[]).map((id) => (
          <LayerCard key={id} label={BASEMAPS[id].label} thumb={BASEMAPS[id].thumb}
                     on={p.basemap === id} onClick={() => p.onBasemap(id)} />
        ))}
      </div>
      <div className="layer-row two">
        {steep("bratthet")}
        {steep("bratthet_utlop")}
      </div>
      {slider("Bratthet", p.steepOpacity, p.onSteepOpacity)}
      {slider("Korridor", p.corridorOpacity, p.onCorridorOpacity)}
    </Section>
  );
}

// --- the rule: presets and two step lines ----------------------------------------

type StepProps<T> = {
  steps: T[];
  value: T;
  /** The value the case's Best has on this line, ringed. */
  best: T | undefined;
  label: (v: T) => string;
  title: (v: T) => string;
  onPick: (v: T) => void;
};

function StepLine<T>({ steps, value, best, label, title, onPick }: StepProps<T>) {
  return (
    <div className="width-line" style={{ gridTemplateColumns: `repeat(${steps.length}, 1fr)` }}>
      <div className="width-track" />
      {steps.map((s) => (
        <button key={String(s)} className={`wstep disk ${s === value ? "picked" : ""} ${s === best ? "now" : ""}`}
                title={title(s)} onClick={() => onPick(s)}>
          <span className="dot" />
          <span className="wlabel">{label(s)}</span>
          <span className="wnow">{s === best ? "best" : ""}</span>
        </button>
      ))}
    </div>
  );
}

type RuleProps = {
  session: Session;
  config: Config;
  picture: Picture | null;
  choice: Choice;
  onConfig: (c: Config) => void;
};

export function RulePanel({ session, config, picture, choice, onConfig }: RuleProps) {
  const key = configKey(config);
  const best = choice.best && choice.best !== "ingen" ? parseKey(choice.best) : null;
  return (
    <Section title="Regel" aside={<span className="rule-name">{configLabel(key, session.presets)}</span>}>
      <div className="preset-row">
        {session.presets.map((p, i) => (
          <button key={p.key} className={`preset ${p.key === key ? "on" : ""} ${choice.ok.includes(p.key) ? "ok" : ""}`}
                  title={`${p.label} – ${p.about} (${i + 1})`} onClick={() => onConfig(parseKey(p.key)!)}>
            <b>{p.letter}</b>
            <span>{p.label}</span>
            {choice.best === p.key && <i className="preset-best">best</i>}
          </button>
        ))}
      </div>
      <div className="step-block">
        <div className="step-name">Utoning utenfor lettere bånd <kbd>↑</kbd><kbd>↓</kbd></div>
        <StepLine steps={session.steps.reach} value={config.reach} best={best?.reach} label={reachShort}
                  title={(r) => reachLabel(r)} onPick={(reach) => onConfig({ ...config, reach })} />
      </div>
      <div className="step-block">
        <div className="step-name">Fjern smale kanter <kbd>Shift</kbd><kbd>↑</kbd><kbd>↓</kbd></div>
        <StepLine steps={session.steps.rim} value={config.rim} best={best?.rim} label={rimShort}
                  title={(r) => `Vanskeligere striper ${rimLabel(r).toLowerCase()} inntil et lettere bånd fjernes`}
                  onPick={(rim) => onConfig({ ...config, rim })} />
      </div>
      <div className="step-block">
        <div className="step-name">Delt grunn etter skillet <kbd>N</kbd></div>
        <div className="segmented split-seg">
          {SHARES.map(([s, label, about]) => (
            <button key={s} className={`${config.share === s ? "picked" : ""} ${best && best.share === s ? "best-mark" : ""}`}
                    title={about} onClick={() => onConfig({ ...config, share: s })}>
              {label}
            </button>
          ))}
        </div>
      </div>
      <p className="width-readout">
        {picture?.kept_pct !== undefined
          ? <>Beholder <b>{picture.kept_pct} %</b> av egen grunn · <b>{picture.shown_ha} ha</b> i egen farge</>
          : "Tegner …"}
      </p>
    </Section>
  );
}

// --- the choice ----------------------------------------------------------------------

type ChoiceProps = {
  presets: Preset[];
  config: Config;
  choice: Choice;
  onBest: () => void;
  onOk: () => void;
  onNone: () => void;
  onLoad: (key: string) => void;
  onDropOk: (key: string) => void;
};

export function ChoicePanel({ presets, config, choice, onBest, onOk, onNone, onLoad, onDropOk }: ChoiceProps) {
  const key = configKey(config);
  const isBest = choice.best === key;
  const isOk = choice.ok.includes(key);
  return (
    <Section title="Valg" aside={isChosen(choice) && <button className="mini-btn" onClick={() => onLoad("")}>Nullstill</button>}>
      <div className="choice-btns">
        <button className={`choice-btn best ${isBest ? "on" : ""}`} aria-pressed={isBest} onClick={onBest}>
          {isBest && <CheckIcon size={16} />} Best <kbd>B</kbd>
        </button>
        <button className={`choice-btn ok ${isOk ? "on" : ""}`} aria-pressed={isOk} onClick={onOk}>
          {isOk && <CheckIcon size={16} />} Også OK <kbd>O</kbd>
        </button>
        <button className={`choice-btn none ${choice.best === "ingen" ? "on" : ""}`} onClick={onNone}>
          Ingen er gode <kbd>0</kbd>
        </button>
      </div>
      {(choice.best || choice.ok.length > 0) && (
        <div className="chips">
          {choice.best && (
            <span className="chip best">
              <button onClick={() => choice.best !== "ingen" && onLoad(choice.best!)}>Best: {configLabel(choice.best, presets)}</button>
            </span>
          )}
          {choice.ok.filter((k) => k !== choice.best).map((k) => (
            <span key={k} className="chip">
              <button onClick={() => onLoad(k)}>OK: {configLabel(k, presets)}</button>
              <button className="chip-x" title="Ikke OK likevel" onClick={() => onDropOk(k)}><CloseIcon /></button>
            </span>
          ))}
        </div>
      )}
    </Section>
  );
}

// --- the case --------------------------------------------------------------------------

export function CasePanel({ c }: { c: Case }) {
  return (
    <Section title="Overlapper med">
      <div className="partners">
        {c.partners.map((p) => (
          <span key={p.id} className="partner"><ClassDot colour={p.colour} /> <b>{p.id}</b> {CLASS_LABEL[p.colour].toLowerCase()} · {p.ha} ha</span>
        ))}
      </div>
      <p className="case-facts">
        {c.ha} ha · {Math.round(c.share * 100)} % under en lettere · egen grunn {c.own_ha} ha · reglene ulike på {c.diff_ha} ha
      </p>
    </Section>
  );
}

export function NotePanel({ note, onNote, onDone }: { note: string; onNote: (t: string) => void; onDone: () => void }) {
  return (
    <Section title="Notat">
      <textarea className="common" value={note} rows={2} maxLength={4000}
                placeholder="Hva er galt, hva ville vært riktig her …" onChange={(e) => onNote(e.target.value)} onBlur={onDone} />
    </Section>
  );
}

// --- help ---------------------------------------------------------------------------------

const SHORTCUTS: [string, string][] = [
  ["← →", "Forrige / neste korridor i listen"],
  ["1 2 3 4 5", "Regel A–E"],
  ["↑ ↓", "Utoning: mindre / mer"],
  ["Shift ↑ ↓", "Fjern smale kanter: mindre / mer"],
  ["N", "Delt grunn: neste valg"],
  ["Space", "Bytt mellom Overlapp og Regel"],
  ["T", "Begge kartene / ett kart"],
  ["B", "Best (av/på)"],
  ["O", "Også OK (av/på)"],
  ["0", "Ingen er gode"],
  ["L", "Omriss av/på"],
  ["F", "Skjul sidepanelet, Esc viser det igjen"],
];

export function ShortcutHelp({ presets, onClose }: { presets: Preset[]; onClose: () => void }) {
  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal wide" onClick={(e) => e.stopPropagation()}>
        <h2>Overlappvalg</h2>
        <p className="lead small">
          Hver sak er én korridor som overlapper en <b>lettere</b>. <b>Overlapp</b> viser korridorene oppå hverandre,
          lettere øverst; <b>Regel</b> viser kartet slik valgt regel tegner det. Det tynne omrisset er hver korridor slik
          den ser ut alene – det som er innenfor uten farge, er tatt bort. Velg <b>Best</b> for korridoren og merk andre
          som også ville vært greie (<b>Også OK</b>): det er OK-merkene som viser om én regel fungerer overalt.
        </p>
        <dl className="rule-help">
          {presets.map((p) => (
            <div key={p.key}><dt>{p.letter} · {p.label}</dt><dd>{p.about}</dd></div>
          ))}
        </dl>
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
