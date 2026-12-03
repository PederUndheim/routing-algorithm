import { hasClass, hasNote, type CorridorInfo, type Feedback, type KastClass } from "./types";

/** The list's filters. Status is about the user's own feedback: everything,
 *  the corridors where they set another class, or those they commented on. */
export type Status = "all" | "class" | "note";
export type Filters = { region: string | null; kast: KastClass | null; status: Status };

export const NO_FILTERS: Filters = { region: null, kast: null, status: "all" };

export const isFiltered = (f: Filters) => f.region !== null || f.kast !== null || f.status !== "all";

export function applyFilters(corridors: CorridorInfo[], feedback: Record<number, Feedback>, f: Filters): CorridorInfo[] {
  return corridors.filter((c) => {
    if (f.region !== null && c.region !== f.region) return false;
    if (f.kast !== null && c.kast !== f.kast) return false;
    if (f.status === "class") return hasClass(feedback[c.id]);
    if (f.status === "note") return hasNote(feedback[c.id]);
    return true;
  });
}

/** The corridor `dir` steps from `id` in `list`, or null past either end. If
 *  `id` is not in the list (filtered away), the nearest by number in that
 *  direction. */
export function stepFrom(list: CorridorInfo[], id: number, dir: 1 | -1): number | null {
  const at = list.findIndex((c) => c.id === id);
  if (at >= 0) return list[at + dir]?.id ?? null;
  const next = dir === 1 ? list.find((c) => c.id > id) : [...list].reverse().find((c) => c.id < id);
  return next?.id ?? null;
}
