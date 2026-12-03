import type { Choice, ChoicePatch, Picture, Session } from "./types";

export const API_BASE = "http://127.0.0.1:8797";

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

export const fetchSession = (meeting: string) => request<Session>("GET", `/api/session?meeting=${meeting}`);

/** A configuration's picture ("raw" = the corridors on top of each other); drawn on first ask. */
export const fetchPicture = (meeting: string, caseId: number, config: string) =>
  request<Picture>("GET", `/api/picture?meeting=${meeting}&case=${caseId}&config=${encodeURIComponent(config)}`);

export const fetchOutlines = (meeting: string, caseId: number) =>
  request<GeoJSON.FeatureCollection>("GET", `/api/outlines?meeting=${meeting}&case=${caseId}`);

const saveChoice = (meeting: string, caseId: number, patch: ChoicePatch) =>
  request<Choice>("POST", "/api/choice", { meeting, case: caseId, patch });

export const pngUrl = (png: string) => `${API_BASE}${png}`;

export type SaveState = { kind: "saved" } | { kind: "saving" } | { kind: "error"; message: string };

/** Changes per case, merged and sent after a pause (text) or at once - as
 *  Korridorjustering's Saver. One user on localhost. */
export class Saver {
  private pending = new Map<string, ChoicePatch>();
  private timer: ReturnType<typeof setTimeout> | null = null;
  private listeners = new Set<(s: SaveState) => void>();
  private onSaved: (meeting: string, caseId: number, row: Choice) => void;

  constructor(onSaved: (meeting: string, caseId: number, row: Choice) => void) {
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

  push(meeting: string, caseId: number, patch: ChoicePatch, delayMs = 0) {
    const k = `${meeting}/${caseId}`;
    this.pending.set(k, { ...(this.pending.get(k) ?? {}), ...patch });
    if (this.timer) clearTimeout(this.timer);
    this.emit({ kind: "saving" });
    this.timer = setTimeout(() => void this.flush(), delayMs);
  }

  async flush() {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    const batch = [...this.pending.entries()];
    this.pending.clear();
    if (!batch.length) return;
    try {
      for (const [k, patch] of batch) {
        const [meeting, id] = k.split("/");
        this.onSaved(meeting, Number(id), await saveChoice(meeting, Number(id), patch));
      }
      if (!this.pending.size) this.emit({ kind: "saved" });
    } catch (e) {
      for (const [k, patch] of batch) this.pending.set(k, { ...patch, ...(this.pending.get(k) ?? {}) });
      this.emit({ kind: "error", message: (e as Error).message });
    }
  }
}
