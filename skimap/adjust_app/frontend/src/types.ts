export type KastClass = "green" | "blue" | "red" | "black";
export type Step = -1 | 0 | 1;

export const EDITS = ["midpoint", "endpoint", "trim", "split", "other", "remove"] as const;
export type Edit = (typeof EDITS)[number];
export type ToursField = "midpointTours" | "endpointTours" | "trimTours" | "split1Tours" | "split2Tours" | "otherTours";
/** The new tour ids an edit gave; a split has one field per new tour instead. */
export const EDIT_TOURS: Record<Exclude<Edit, "remove" | "split">, ToursField> = {
  midpoint: "midpointTours", endpoint: "endpointTours", trim: "trimTours", other: "otherTours",
};
export const EDIT_LABEL: Record<Edit, string> = {
  midpoint: "Nytt mellompunkt", endpoint: "Endre start/slutt", trim: "Fjern variant/del",
  split: "Del i to turer", other: "Annet", remove: "Slett korridor",
};

/** What is decided and done for one corridor - see backend/store.py. */
export type Row = {
  noChange: boolean;
  /** The width for the final routing, as slack in percent, or null to keep it. */
  width: number | null;
  /** The model for the final routing, or null to keep it. */
  model: string | null;
  otherWhat: string;
  note: string;
  /** The corridor's class when it is not the consensus's (null: the consensus's stands). */
  kast: KastClass | null; sub: Step;
  /** A split tour's class when it is not the consensus's (null: the consensus's stands). */
  split1Kast: KastClass | null; split1Sub: Step;
  split2Kast: KastClass | null; split2Sub: Step;
  /** Round 2: per tour id, the model and width that leg is built with when not the corridor's. */
  legs: Record<string, LegOwn>;
  /** Round 2: the legs of a re-routed or split corridor are settled. */
  legsDone: boolean;
  /** Written by the server with legsDone: each leg's start and end then. */
  legsSeen?: Record<string, number[]>;
  updatedAt?: string;
} & Record<Edit, boolean> & Record<ToursField, string>;

export type RowPatch = Partial<Omit<Row, "updatedAt">>;

export const EMPTY_ROW: Row = {
  noChange: false, width: null, model: null, otherWhat: "", note: "",
  midpoint: false, endpoint: false, trim: false, split: false, other: false, remove: false,
  midpointTours: "", endpointTours: "", trimTours: "", split1Tours: "", split2Tours: "", otherTours: "",
  kast: null, sub: 0, split1Kast: null, split1Sub: 0, split2Kast: null, split2Sub: 0,
  legs: {}, legsDone: false,
};

/** The new tour ids an edit gave, as one text (a split: "1: … / 2: …"). */
export const editIds = (r: Row, e: Exclude<Edit, "remove">) => {
  if (e !== "split") return r[EDIT_TOURS[e]].trim();
  const [a, b] = [r.split1Tours.trim(), r.split2Tours.trim()];
  return a || b ? `1: ${a || "–"} / 2: ${b || "–"}` : "";
};

export const isDone = (r: Row | null | undefined) =>
  !!r && (r.noChange || r.width !== null || !!r.model || !!r.kast || EDITS.some((e) => r[e]));
export const hasFix = (r: Row | null | undefined) => !!r && EDITS.some((e) => r[e]);

/** A step on the width line: on disk, cut from the standard band, or only by routing. */
export type WidthStep = { pct: number; label: string; source: "disk" | "cut" | "routing"; name: string | null };

/** A tour in the corridor: its model and width now (width null if not a step). */
export type Part = { fid: number; model: string; width: number | null };

export type Meeting = { id: string; label: string; experts: { id: string; name: string }[] };

export type Kind = "konsensus" | "ekspert" | null;

export type CorridorRow = {
  id: number;
  region: string;
  meeting: string | null;
  bbox: [number, number, number, number];
  kind: Kind;
  parts: Part[];
  consensus: {
    kast: KastClass | null; sub: Step; how: string; size: Step; sizeSplit: boolean;
    midpoint: boolean; endpoint: boolean; split: boolean; other: boolean; remove: boolean; hasNote: boolean;
  };
  plan: Row | null;
  next: NextSummary;
  /** What the last merge found, or null if never merged. */
  merged: { ok: boolean; problems: string[] } | null;
};

// --- round 2: what each corridor becomes, tour by tour (backend/legs.py) ------------

export type LegOwn = { model: string | null; width: number | null };
export type LegStatus = "uendret" | "flyttet" | "ny" | "mangler";
export type Leg = {
  fid: number;
  status: LegStatus;
  /** Models with a route made from the tour as it is now. */
  models: string[];
  /** What an unchanged tour has now. */
  now: { model: string; width: number | null } | null;
  /** Per model, the widths over 20 % routed for this tour (adjust_app.route_wide). */
  wide?: Record<string, number[]>;
};

/** A corridor built from its legs (backend/merge.py), one per corridor it becomes. */
export type MergedGroup = {
  n: number; id: number; provisional: boolean; name: string; ok: boolean; problems: string[];
  pieces?: number; areaKm2?: number; beforeKm2?: number | null;
  junctions?: { tours: number[]; cover: number; legsCover: number; ratio: number; widths: number[] }[];
  png?: string; bounds?: Bounds; tif?: string; signature?: string;
};
export type Merged = { corridor: number; action: Action; groups: MergedGroup[] };
export type Group = { n: number; id: number | null; legs: Leg[] };
export type Action = "keep" | "update" | "reroute" | "split" | "remove";
export type Attention = "ruting" | "velg" | "sjekk" | "advarsel" | null;
export type Next = {
  action: Action; groups: Group[]; warnings: string[]; unrouted: number[]; attention: Attention;
  /** Tours edited in ArcGIS after "Leggene er ferdige". */
  changed: number[];
};
export type NextSummary = Pick<Next, "action" | "attention" | "warnings">;

export const ACTION_LABEL: Record<Action, string> = {
  keep: "Uendret", update: "Ny bredde/modell/klasse", reroute: "Rutes på nytt", split: "Deles i to", remove: "Slettes",
};
export const ATTENTION_LABEL: Record<Exclude<Attention, null>, string> = {
  ruting: "Venter på ruting", velg: "Velg modell", sjekk: "Sjekk leggene", advarsel: "Advarsel",
};

export type Session = {
  sources: { consensus: string | null; validation: string | null };
  /** Settings Hent ferske data still lacks (backend/fresh.py); empty when ready. */
  freshMissing: string[];
  meetings: Meeting[];
  widths: WidthStep[];
  models: { name: string; label: string }[];
  corridors: CorridorRow[];
  round2Models: string[];
  /** Tours in tours.gpkg in no corridor, now or planned. */
  orphans: number[];
};

/** What the consensus says, as the meeting app shows it. */
export type Effective = {
  kast: KastClass | null; sub: Step; how: string; reopened: boolean;
  size: Step; sizeFrom: string | null; sizeSplit: boolean;
  midpoint: boolean; endpoint: boolean; split: boolean; other: boolean; remove: boolean;
  note: string; midpointWhere: string; endpointWhere: string; otherWhat: string;
  split1Where: string; split2Where: string;
  split1Kast: KastClass | null; split1Sub: Step; split2Kast: KastClass | null; split2Sub: Step;
};

export type ExpertCard = {
  id: string; name: string; kast: KastClass | null; sub: Step; size: Step;
  note: string; doubt: boolean; problematic: boolean;
};

export type CorridorDetail = {
  id: number;
  region: string;
  meeting: string | null;
  lengthM: number;
  consensus: Effective;
  experts: ExpertCard[];
  /** Each tour, with the models that have its band. */
  parts: (Part & { models: string[] })[];
  plan: Row | null;
  next: Next;
};

export type Bounds = { west: number; south: number; east: number; north: number };
export type Picture = { png: string; bounds: Bounds };

export const KAST_LABEL: Record<KastClass, string> = { green: "Grønn", blue: "Blå", red: "Rød", black: "Svart" };
export const KAST_COLOUR: Record<KastClass, string> = {
  green: "#2f9e44", blue: "#1c6dd0", red: "#d9302c", black: "#1d1d1f",
};
export const SUB_MARK: Record<Step, string> = { [-1]: " −", 0: "", 1: " +" };
