"use client";

import Link from "next/link";
import { useState } from "react";

import { api, type Schemas, unwrap } from "@/api/client";
import { Alert, errorText } from "@/components/states";
import { Badge, Field } from "@/components/ui";
import { t } from "@/i18n";
import { moment } from "@/lib/format";
import { useSession } from "@/lib/session";

type Answer = Schemas["AssignmentAnswerEnum"];

/** Une demande reçue : Accepter en un geste ; Refuser et Demander des précisions ouvrent un seul champ. */
export function RequestCard({ request, onAnswered }: { request: Schemas["PendingAssignment"]; onAnswered: (answer: Answer) => void }) {
  const { me } = useSession();
  const [mode, setMode] = useState<"declined" | "clarification">();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const mission = request.mission;

  async function answer(response: Answer) {
    setBusy(true);
    setError("");
    try {
      await unwrap(
        api.POST("/api/v1/assignments/{assignment_id}/responses", {
          params: { path: { assignment_id: request.id } },
          body: { response, message: message || undefined },
        }),
      );
      onAnswered(response);
    } catch (cause) {
      setError(errorText(cause));
      setBusy(false);
    }
  }

  return (
    <article className="stack" aria-label={mission.title}>
      <div className="row-between">
        <div>
          <h3>
            <Link href={`/missions/${mission.id}`}>{mission.title}</Link>
          </h3>
          <p className="muted">{t.requests.from(mission.requester.full_name)}</p>
        </div>
        {request.response === "reconfirm" ? <Badge value="reconfirm" labels={t.response} /> : null}
      </div>
      {request.response === "reconfirm" ? <Alert kind="warning">{t.requests.reconfirm}</Alert> : null}
      {mission.brief ? <p className="pre">{mission.brief}</p> : null}
      <p>
        {mission.event ? `${moment(mission.event.start_at, me.timezone)}${mission.event.location ? `, ${mission.event.location}` : ""}. ` : ""}
        {request.due_at ? t.requests.answerBefore(moment(request.due_at, me.timezone)) : ""}
      </p>
      <Alert>{error}</Alert>
      {mode ? (
        <form
          className="stack"
          onSubmit={(event) => {
            event.preventDefault();
            void answer(mode);
          }}
        >
          <Field label={mode === "declined" ? t.requests.declineReason : t.requests.clarifyMessage}>
            {(props) => <textarea {...props} required autoFocus value={message} onChange={(e) => setMessage(e.target.value)} />}
          </Field>
          <div className="row">
            <button type="submit" className="button" disabled={busy}>
              {t.common.send}
            </button>
            <button type="button" className="button button-secondary" onClick={() => setMode(undefined)}>
              {t.common.cancel}
            </button>
          </div>
        </form>
      ) : (
        <div className="row">
          <button type="button" className="button" disabled={busy} onClick={() => void answer("accepted")}>
            {t.requests.accept}
          </button>
          <button type="button" className="button button-secondary" disabled={busy} onClick={() => setMode("clarification")}>
            {t.requests.clarify}
          </button>
          <button type="button" className="button button-danger" disabled={busy} onClick={() => setMode("declined")}>
            {t.requests.decline}
          </button>
        </div>
      )}
    </article>
  );
}
