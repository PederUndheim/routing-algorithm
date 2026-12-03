import type { Leg, Row } from "./types";

export const STD_PCT = 20;

export type Choice = {
  model: string | null;
  width: number;
  /** Where each comes from: set on the leg, the corridor's (round 1), or what the tour has now. */
  modelFrom: "legg" | "korridor" | "nå" | null;
  widthFrom: "legg" | "korridor" | "nå";
};

/** A leg's model and width as it would be built - the same rule as
 *  backend/legs.py `choice`: its own, else the corridor's, else what it has now. */
export function choose(row: Row, leg: Leg): Choice {
  const stored = row.legs?.[String(leg.fid)];
  // Never a model with a stale route.
  const own = stored && { ...stored, model: stored.model && leg.models.includes(stored.model) ? stored.model : null };
  const corridorModel = row.model && leg.models.includes(row.model) ? row.model : null;
  const model = own?.model ?? corridorModel ?? leg.now?.model ?? null;
  const width = own?.width ?? row.width ?? leg.now?.width ?? STD_PCT;
  return {
    model,
    width,
    modelFrom: own?.model ? "legg" : model && model === corridorModel ? "korridor" : model ? "nå" : null,
    widthFrom: own?.width != null ? "legg" : row.width !== null ? "korridor" : "nå",
  };
}
