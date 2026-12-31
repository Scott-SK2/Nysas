import * as Crypto from "expo-crypto";
import createClient from "openapi-fetch";

import type { components, paths } from "./schema";
import { tokenStore } from "./tokens";

export type Schemas = components["schemas"];

export const API_URL = (process.env.EXPO_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

/** Erreur de l'API au format du cahier (7.2), ou panne réseau (code OFFLINE). */
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public fields: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

// Le jeton d'accès (15 minutes) ne vit qu'en mémoire ; seul le jeton de renouvellement est conservé.
let access: string | null = null;
let refreshing: Promise<boolean> | null = null;
let onSessionLost: () => void = () => undefined;

export function setSessionLostHandler(handler: () => void) {
  onSessionLost = handler;
}

export async function openSession(pair: { access: string; refresh: string }) {
  access = pair.access;
  await tokenStore.write(pair.refresh);
}

export async function closeSession() {
  access = null;
  await tokenStore.clear();
}

export const currentRefreshToken = () => tokenStore.read();

/** Rotation : chaque renouvellement remplace le jeton conservé. Un seul renouvellement à la fois. */
export function refresh(): Promise<boolean> {
  refreshing ??= (async () => {
    const stored = await tokenStore.read();
    if (!stored) return false;
    let response: Response;
    try {
      response = await fetch(`${API_URL}/api/v1/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh: stored }),
      });
    } catch {
      throw new ApiError(0, "OFFLINE", "");
    }
    if (!response.ok) {
      // Jeton refusé (expiré, révoqué, compte fermé) : la session est terminée. Une panne serveur ne la ferme pas.
      if (response.status === 401) {
        await closeSession();
        onSessionLost();
      }
      return false;
    }
    await openSession((await response.json()) as { access: string; refresh: string });
    return true;
  })().finally(() => {
    refreshing = null;
  });
  return refreshing;
}

/** fetch avec le jeton d'accès ; sur 401, renouvelle une fois puis rejoue la même requête. */
export async function authFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const send = () => {
    const headers = new Headers(init.headers);
    if (access) headers.set("Authorization", `Bearer ${access}`);
    return fetch(url, { ...init, headers });
  };
  try {
    if (!access && !url.includes("/api/v1/auth/")) await refresh();
    let response = await send();
    if (response.status === 401 && !url.includes("/api/v1/auth/") && (await refresh())) response = await send();
    return response;
  } catch (cause) {
    throw cause instanceof ApiError ? cause : new ApiError(0, "OFFLINE", "");
  }
}

export const api = createClient<paths>({
  baseUrl: API_URL,
  // La requête est relue en texte : même comportement sur iOS, Android et navigateur, et rejeu possible.
  fetch: async (request: Request) => {
    const body = ["GET", "HEAD"].includes(request.method) ? undefined : await request.text();
    const headers: Record<string, string> = {};
    request.headers.forEach((value, key) => {
      headers[key] = value;
    });
    return authFetch(request.url, { method: request.method, headers, body: body || undefined });
  },
});

api.use({
  onRequest({ request }) {
    // Une clé par action de l'utilisateur ; le rejeu après renouvellement réutilise la même.
    if (request.method === "POST" && !request.headers.has("Idempotency-Key")) {
      request.headers.set("Idempotency-Key", Crypto.randomUUID());
    }
    return request;
  },
});

type Result<T> = { data?: T; error?: unknown; response: Response };
type ErrorBody = { error?: { code?: string; message?: string; fields?: Record<string, unknown> } };

export function toApiError(status: number, body: unknown) {
  const error = (body as ErrorBody | undefined)?.error;
  return new ApiError(status, error?.code ?? "ERROR", error?.message ?? "", error?.fields ?? {});
}

/** Renvoie la donnée ou lève une ApiError. */
export async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call;
  if (response.ok) return data as T;
  throw toApiError(response.status, error);
}
