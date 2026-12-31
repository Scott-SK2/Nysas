"use client";

import { useId } from "react";

import { t } from "@/i18n";

type FieldProps = {
  label: string;
  help?: string;
  optional?: boolean;
  children: (props: { id: string; "aria-describedby"?: string }) => React.ReactNode;
};

/** Champ de formulaire : libellé toujours visible et relié au contrôle. */
export function Field({ label, help, optional, children }: FieldProps) {
  const id = useId();
  const helpId = `${id}-help`;
  return (
    <div className="field">
      <label htmlFor={id}>
        {label}
        {optional ? <span className="muted"> ({t.common.optional})</span> : null}
      </label>
      {children({ id, "aria-describedby": help ? helpId : undefined })}
      {help ? (
        <p id={helpId} className="muted small">
          {help}
        </p>
      ) : null}
    </div>
  );
}

const TONE: Record<string, string> = {
  draft: "neutral", awaiting_response: "waiting", confirmed: "info", in_progress: "info", blocked: "danger",
  in_review: "waiting", done: "success", cancelled: "neutral",
  pending: "waiting", accepted: "success", declined: "danger", clarification: "waiting", expired: "danger", reconfirm: "waiting",
  proposed: "waiting", approved: "info", executing: "info", succeeded: "success", failed: "danger", rejected: "neutral",
};

/** Étiquette d'état. Le texte porte le sens ; la couleur ne fait que l'appuyer. */
export function Badge({ value, labels, tone }: { value: string; labels: Record<string, string>; tone?: string }) {
  return <span className={`badge badge-${tone ?? TONE[value] ?? "neutral"}`}>{labels[value] ?? value}</span>;
}

export function PageTitle({ children, action }: { children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <header className="page-title">
      <h1>{children}</h1>
      {action}
    </header>
  );
}

export function Section({ title, children }: { title: string; children: React.ReactNode }) {
  const id = useId();
  return (
    <section className="card" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      {children}
    </section>
  );
}
