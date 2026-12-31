import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

export type Schemas = components["schemas"];

/** Erreur de l'API au format du cahier (7.2), ou panne réseau (code OFFLINE). */
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public fields: Record<string, unknown> = {},
    public correlationId = "",
  ) {
    super(message);
  }
}

function cookie(name: string): string {
  const found = document.cookie.split("; ").find((row) => row.startsWith(`${name}=`));
  return found ? decodeURIComponent(found.slice(name.length + 1)) : "";
}

const SAFE = ["GET", "HEAD", "OPTIONS"];
let refreshing: Promise<boolean> | null = null;

async function send(request: Request): Promise<Response> {
  // Le jeton anti-CSRF est relu à chaque envoi : il change à chaque renouvellement de session.
  const headers = new Headers(request.headers);
  if (!SAFE.includes(request.method)) headers.set("X-CSRF-Token", cookie("nysas_csrf"));
  return fetch(new Request(request, { headers, credentials: "same-origin" }));
}

function refresh(): Promise<boolean> {
  refreshing ??= fetch("/api/v1/auth/refresh", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": cookie("nysas_csrf") },
    body: "{}",
    credentials: "same-origin",
  })
    .then((response) => response.ok)
    .catch(() => false)
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

/** Envoie la requête ; sur 401, renouvelle la session une fois puis rejoue la même requête. */
async function sessionFetch(request: Request): Promise<Response> {
  const retry = request.clone();
  let response: Response;
  try {
    response = await send(request);
    if (response.status === 401 && !new URL(request.url).pathname.startsWith("/api/v1/auth/") && (await refresh())) {
      response = await send(retry);
    }
  } catch {
    throw new ApiError(0, "OFFLINE", "");
  }
  return response;
}

export const api = createClient<paths>({ baseUrl: "", fetch: sessionFetch });

api.use({
  onRequest({ request }) {
    // Une clé par action de l'utilisateur ; le rejeu après renouvellement de session réutilise la même.
    if (request.method === "POST" && !request.headers.has("Idempotency-Key")) {
      request.headers.set("Idempotency-Key", crypto.randomUUID());
    }
    return request;
  },
});

type Result<T> = { data?: T; error?: unknown; response: Response };

/** Renvoie la donnée ou lève une ApiError. */
export async function unwrap<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call;
  if (response.ok) return data as T;
  const body = (error as { error?: { code?: string; message?: string; fields?: Record<string, unknown>; correlation_id?: string } })?.error;
  throw new ApiError(
    response.status,
    body?.code ?? "ERROR",
    body?.message ?? "",
    body?.fields ?? {},
    body?.correlation_id ?? response.headers.get("X-Correlation-Id") ?? "",
  );
}
