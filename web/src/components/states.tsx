"use client";

import type { ApiError } from "@/api/client";
import { t } from "@/i18n";
import type { Query } from "@/lib/useQuery";

export function Loading() {
  return (
    <p className="state" role="status">
      {t.common.loading}
    </p>
  );
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="state state-empty">{children}</p>;
}

/** Erreur de chargement : hors ligne, accès refusé, introuvable ou panne. */
export function Failure({ error, onRetry }: { error: ApiError; onRetry?: () => void }) {
  const [title, text] =
    error.code === "OFFLINE"
      ? [t.states.offlineTitle, t.states.offlineText]
      : error.status === 403
        ? [t.states.forbiddenTitle, error.message || t.states.forbiddenText]
        : error.status === 404
          ? [t.states.notFoundTitle, t.states.notFoundText]
          : [t.states.errorTitle, t.states.errorText];
  const retryable = error.status !== 403 && error.status !== 404;
  return (
    <div className="state state-error" role="alert">
      <h2>{title}</h2>
      <p>{text}</p>
      {error.correlationId && retryable ? <p className="muted small">{t.common.reference(error.correlationId)}</p> : null}
      {onRetry && retryable ? (
        <button type="button" className="button" onClick={onRetry}>
          {t.common.retry}
        </button>
      ) : null}
    </div>
  );
}

/** Affiche chargement, erreur ou contenu d'une requête. `children` reçoit la donnée chargée. */
export function Resource<T>({ query, children }: { query: Query<T>; children: (data: T) => React.ReactNode }) {
  if (query.data !== undefined) return <div aria-busy={query.loading}>{children(query.data)}</div>;
  if (query.error) return <Failure error={query.error} onRetry={() => void query.reload()} />;
  return <Loading />;
}

/** Message d'une action qui a échoué (formulaire, bouton). */
export function errorText(error: unknown): string {
  const failure = error as ApiError;
  if (failure?.code === "VALIDATION_ERROR") {
    const details = Object.values(failure.fields ?? {}).flat().filter((x) => typeof x === "string");
    // Sans détail par champ, le message du serveur dit précisément ce qui est refusé.
    if (details.length === 0) return failure.message || t.errors.VALIDATION_ERROR!;
    return [t.errors.VALIDATION_ERROR, ...details].join(" ");
  }
  if (failure?.status === 403 || failure?.code === "INVALID_TRANSITION") return failure.message || t.errors[failure.code] || t.errors.ERROR!;
  return t.errors[failure?.code ?? "ERROR"] ?? failure?.message ?? t.errors.ERROR!;
}

export function Alert({ kind = "error", children }: { kind?: "error" | "success" | "info" | "warning"; children: React.ReactNode }) {
  if (!children) return null;
  return (
    <p className={`alert alert-${kind}`} role={kind === "error" ? "alert" : "status"}>
      {children}
    </p>
  );
}
