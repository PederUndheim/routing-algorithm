export type Bounds = { west: number; south: number; east: number; north: number };
/** A drawn picture; a configuration's also says how much of the corridor's own ground it keeps. */
export type Picture = { png: string; bounds: Bounds; kept_pct?: number; shown_ha?: number };

export type ClassName = "green" | "blue" | "red" | "black" | "purple";
export const CLASS_LABEL: Record<ClassName, string> = {
  green: "Grønn", blue: "Blå", red: "Rød", black: "Svart", purple: "Lilla",
};
/** As the other apps; purple as the consensus app's violet. */
export const CLASS_COLOUR: Record<ClassName, string> = {
  green: "#2f9e44", blue: "#1c6dd0", red: "#d9302c", black: "#1d1d1f", purple: "#6d28d9",
};

export type Partner = { id: number; colour: ClassName; ha: number };
export type Case = {
  id: number;
  colour: ClassName;
  ha: number;
  under_ha: number;
  share: number;
  partners: Partner[];
  diff_ha: number;
  own_ha: number;
  others: number[];
  bbox: [number, number, number, number];
};

export type Preset = { letter: string; label: string; key: string; about: string };
export type Choice = { best: string | null; ok: string[]; note: string; at?: string };
export type ChoicePatch = Partial<Pick<Choice, "best" | "ok" | "note">>;
export const EMPTY_CHOICE: Choice = { best: null, ok: [], note: "" };
export const isChosen = (c: Choice | null | undefined) => !!c?.best;

export type Meeting = { id: string; label: string; built: boolean; cases: number; chosen: number };
export type Session = {
  meetings: Meeting[];
  meeting: string;
  steps: { reach: (number | null)[]; rim: number[] };
  presets: Preset[];
  built: boolean;
  made: string | null;
  leftOut: string[];
  cases: Case[];
  choices: Record<string, Choice>;
};

// --- configurations ------------------------------------------------------------

/** reach: metres outside an easier band a shared trail still fades the harder
 *  one (0 only under it, null the whole shared stretch); rim: harder strips
 *  thinner than this beside an easier band are removed (0 off); share: who
 *  gets ground two corridors both cover (see SHARES). */
export type Share = "tett" | "fast" | "nesten" | "kant" | "naer";
/** From the easier keeping least to most of the shared ground, then the odd one out. */
export const SHARES: [Share, string, string][] = [
  ["tett", "Der tett", "Den lettere får grunnen der den er tett (den gamle regelen)"],
  ["fast", "Hel farge", "Den lettere får grunnen ut til der den har full farge; utenfor gjelder den gamle regelen"],
  ["nesten", "Nesten ut", "Den lettere får grunnen nesten helt ut – til der fargen begynner å bli gjennomsiktig; den svake ytterkanten går etter den gamle regelen"],
  ["kant", "Helt ut", "Den lettere får hele sitt bånd helt ut til kanten, også den svake ytterkanten; den vanskeligere vises bare der den er alene"],
  ["naer", "Nærmeste", "Den med nærmeste rute får grunnen – hver tur får terrenget den faktisk går gjennom"],
];
const SUFFIX: Record<Share, string> = { tett: "", fast: "-e15", nesten: "-e10", kant: "-e", naer: "-n" };
const BY_SUFFIX: Record<string, Share> = Object.fromEntries(Object.entries(SUFFIX).map(([s, x]) => [x, s as Share]));
const SHARE_TEXT: Record<Share, string> = {
  tett: " · lettere der tett", fast: " · lettere til hel farge", nesten: " · lettere nesten ut",
  kant: " · lettere helt ut", naer: " · nærmeste rute",
};

export type Config = { reach: number | null; rim: number; share: Share };

export const configKey = (c: Config) => `f${c.reach === null ? "all" : c.reach}-k${c.rim}${SUFFIX[c.share] ?? ""}`;

export const parseKey = (key: string): Config | null => {
  const m = /^f(all|\d+)-k(\d+)(-e15|-e10|-e|-n)?$/.exec(key);
  return m ? { reach: m[1] === "all" ? null : Number(m[1]), rim: Number(m[2]), share: BY_SUFFIX[m[3] ?? ""] } : null;
};

export const reachLabel = (r: number | null) => (r === null ? "Hele strekningen" : r === 0 ? "Bare under" : `${r} m utenfor`);
export const reachShort = (r: number | null) => (r === null ? "Hele" : r === 0 ? "Under" : `${r}`);
export const rimLabel = (r: number) => (r === 0 ? "Av" : `Under ${r} m`);
export const rimShort = (r: number) => (r === 0 ? "Av" : `${r}`);

/** "E · Fjern smale kanter", or the two settings spelt out. */
export const configLabel = (key: string, presets: Preset[]) => {
  if (key === "ingen") return "Ingen er gode";
  const p = presets.find((x) => x.key === key);
  if (p) return `${p.letter} · ${p.label}`;
  const c = parseKey(key);
  return c
    ? `Utoning ${reachLabel(c.reach).toLowerCase()} · kanter ${rimLabel(c.rim).toLowerCase()}${SHARE_TEXT[c.share]}`
    : key;
};
