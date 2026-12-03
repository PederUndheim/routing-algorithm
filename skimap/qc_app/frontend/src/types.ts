export type KastClass = "green" | "blue" | "red" | "black";

/** A user of the app - see backend/feedback.py. */
export type User = {
  id: string;
  name: string;
  /** The regions they look at, in map order. */
  regions: string[];
  createdAt: string;
  /** For trying the app: never exported, can be reset. */
  test?: boolean;
};

/** What one user says about one corridor. Nothing is stored for corridors
 *  only looked at. */
export type Feedback = {
  /** The main class the corridor should have, when the map's is wrong. */
  kast: KastClass | null;
  /** On the class or anything else. */
  note: string;
  updatedAt?: string;
};

export type FeedbackPatch = Partial<Omit<Feedback, "updatedAt">>;

export const EMPTY_FEEDBACK: Feedback = { kast: null, note: "" };

/** One corridor of public/corridors/index.json (prepare.py). */
export type CorridorInfo = {
  id: number;
  region: string;
  /** The class on the map. */
  kast: KastClass;
  /** The corridor image's bounds: west, south, east, north. */
  bbox: [number, number, number, number];
};

export type CorridorIndex = { made: string; corridors: CorridorInfo[] };

export const KAST_CLASSES: KastClass[] = ["green", "blue", "red", "black"];

/** KAST's own names, never the colours: "Enkelt (1)". */
export const KAST_NAME: Record<KastClass, string> = {
  green: "Enkelt", blue: "Utfordrende", red: "Komplekst", black: "Ekstremt",
};
export const KAST_NUMBER: Record<KastClass, number> = { green: 1, blue: 2, red: 3, black: 4 };
export const KAST_LABEL: Record<KastClass, string> = Object.fromEntries(
  (Object.keys(KAST_NAME) as KastClass[]).map((k) => [k, `${KAST_NAME[k]} (${KAST_NUMBER[k]})`]),
) as Record<KastClass, string>;

export const KAST_COLOUR: Record<KastClass, string> = {
  green: "#2f9e44", blue: "#1c6dd0", red: "#d9302c", black: "#1d1d1f",
};

/** A corridor has feedback when either field is set. */
export const hasClass = (f: Feedback | undefined) => !!f?.kast;
export const hasNote = (f: Feedback | undefined) => !!f?.note.trim();
export const hasFeedback = (f: Feedback | undefined) => hasClass(f) || hasNote(f);
