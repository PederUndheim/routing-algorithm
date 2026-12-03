import type { Feedback, FeedbackPatch, User } from "./types";

/** Set at build time by the deploy workflow; localhost for `npm run dev`. */
export const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, "")
  ?? "http://127.0.0.1:8795";

/** Thrown for an answer from the server, as opposed to no answer at all. */
export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

const request = async <T>(code: string, method: string, path: string, body?: unknown): Promise<T> => {
  const response = await fetch(`${API_BASE}${path}`, {
    method,
    // Percent-encoded: a header cannot carry an ø as it is.
    headers: { "Content-Type": "application/json", "X-Access-Code": encodeURIComponent(code) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(response.status, payload.error ?? response.statusText);
  return payload as T;
};

export const fetchUsers = (code: string) => request<User[]>(code, "GET", "/api/users");

export const createUser = (code: string, name: string, regions: string[]) =>
  request<User>(code, "POST", "/api/users", { name, regions });

export const saveRegions = (code: string, user: string, regions: string[]) =>
  request<User>(code, "POST", "/api/regions", { user, regions });

export const fetchFeedback = (code: string, user: string) =>
  request<{ user: string; feedback: Record<string, Feedback> }>(code, "GET",
    `/api/feedback?user=${encodeURIComponent(user)}`);

export type Op = {
  opId: string;
  user: string;
  corridor: number;
  patch: FeedbackPatch;
  clientTs: string;
};

export const sendOp = (code: string, op: Op) =>
  request<{ corridor: number; feedback: Feedback }>(code, "POST", "/api/feedback", op);

export const resetTestUser = (code: string) =>
  request<{ removed: number }>(code, "POST", "/api/reset", { user: "test" });
