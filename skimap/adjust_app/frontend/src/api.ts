import type { CorridorDetail, Merged, Next, Picture, Row, RowPatch, Session } from "./types";

export const API_BASE = "http://127.0.0.1:8793";

const request = async <T>(method: string, path: string, body?: unknown): Promise<T> => {
  const response = await fetch(`${API_BASE}${path}`, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error ?? response.statusText);
  return payload as T;
};

export const fetchSession = () => request<Session>("GET", "/api/session");
export const fetchCorridor = (id: number) => request<CorridorDetail>("GET", `/api/corridor/${id}`);
export const fetchFinal = (id: number) => request<Picture>("GET", `/api/final/${id}`);
export const fetchBand = (fid: number, model: string, pct: number) =>
  request<Picture>("GET", `/api/band?fid=${fid}&model=${encodeURIComponent(model)}&pct=${pct}`);
export const saveRow = (corridor: number, patch: RowPatch) =>
  request<{ corridor: number; plan: Row; next: Next }>("POST", "/api/plan", { corridor, patch });

/** The corridor built from its legs, as saved, with the checks. */
export const fetchMerged = (id: number) => request<Merged>("GET", `/api/merged/${id}`);

/** New backups from the live consensus and validation apps, read at once. */
export const refreshInputs = () => request<{ sources: Session["sources"]; said: Record<string, string> }>("POST", "/api/refresh", {});

/** Read the models' routes again, after routing. */
export const reloadRoutes = () => request<{ tours: number; fresh: Record<string, number> }>("POST", "/api/reload", {});

/** Rut på nytt: route_all.sh run by the API (backend/reroute.py). */
export type RouteRun = {
  running: boolean; started: string | null; finished: string | null;
  rc: number | null; error: string | null; step: string | null;
};
export const fetchRouteRun = () => request<RouteRun>("GET", "/api/route");
export const startRouteRun = () => request<RouteRun>("POST", "/api/route", {});

export const pngUrl =(png: string) => `${API_BASE}${png}`;
export const trackIndexUrl = `${API_BASE}/tiles/tracks/index.json`;
export const trackTileUrl = (version: number) => `${API_BASE}/tiles/tracks/{z}/{x}/{y}.png?v=${version}`;

export type SaveState = { kind: "saved" } | { kind: "saving" } | { kind: "error"; message: string };

/** Changes per corridor, merged and sent after a pause (text) or at once.
 *  One user on localhost, so no retry queue beyond trying again on the next
 *  change or flush. */
export class Saver {
  private pending = new Map<number, RowPatch>();
  private timer: ReturnType<typeof setTimeout> | null = null;
  private listeners = new Set<(s: SaveState) => void>();
  private onSaved: (id: number, plan: Row, next: Next) => void;

  constructor(onSaved: (id: number, plan: Row, next: Next) => void) {
    this.onSaved = onSaved;
  }

  subscribe(fn: (s: SaveState) => void) {
    this.listeners.add(fn);
    return () => void this.listeners.delete(fn);
  }

  private emit(s: SaveState) {
    for (const fn of this.listeners) fn(s);
  }

  get busy() {
    return this.pending.size > 0;
  }

  push(id: number, patch: RowPatch, delayMs = 0) {
    this.pending.set(id, { ...(this.pending.get(id) ?? {}), ...patch });
    if (this.timer) clearTimeout(this.timer);
    this.emit({ kind: "saving" });
    this.timer = setTimeout(() => void this.flush(), delayMs);
  }

  /** Changes not yet stored (after a failed flush). */
  get unsaved() {
    return this.pending.size > 0;
  }

  async flush() {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    const batch = [...this.pending.entries()];
    this.pending.clear();
    if (!batch.length) return;
    try {
      for (const [id, patch] of batch) {
        const { plan, next } = await saveRow(id, patch);
        this.onSaved(id, plan, next);
      }
      if (!this.pending.size) this.emit({ kind: "saved" });
    } catch (e) {
      // Put them back, under anything typed since.
      for (const [id, patch] of batch) this.pending.set(id, { ...patch, ...(this.pending.get(id) ?? {}) });
      this.emit({ kind: "error", message: (e as Error).message });
    }
  }
}
