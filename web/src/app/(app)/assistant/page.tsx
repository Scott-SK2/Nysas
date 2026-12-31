"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { api, ApiError, type Schemas, unwrap } from "@/api/client";
import { Dictation } from "@/components/Dictation";
import { Alert, errorText, Failure } from "@/components/states";
import { Badge, Field, PageTitle } from "@/components/ui";
import { t } from "@/i18n";
import { time } from "@/lib/format";
import { useSession } from "@/lib/session";

type Reply = Schemas["AssistantReply"];
type Turn = { key: string; who: "user"; text: string } | { key: string; who: "assistant"; reply: Reply };

const LINKS: Record<string, (id: string) => string> = {
  mission: (id) => `/missions/${id}`,
  event: () => "/agenda",
  reminder: () => "/agenda",
};

export default function AssistantPage() {
  const { me, membership } = useSession();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [conversationId, setConversationId] = useState<string>();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError>();
  const [hint, setHint] = useState("");
  const input = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const name = turns.find((turn) => turn.who === "assistant")?.reply.assistant.name ?? "Nyota";

  useEffect(() => {
    // Accolades voulues : scrollIntoView peut renvoyer une promesse, qu'un effet ne doit pas renvoyer.
    void end.current?.scrollIntoView({ block: "nearest" });
  }, [turns, busy]);

  if (!membership?.can_use_assistant) return <Failure error={new ApiError(403, "FORBIDDEN", t.assistant.notAllowed)} />;

  async function send(event: React.FormEvent) {
    event.preventDefault();
    const message = text.trim();
    if (!message || busy || !membership) return;
    setBusy(true);
    setError(undefined);
    setHint("");
    setText("");
    setTurns((previous) => [...previous, { key: crypto.randomUUID(), who: "user", text: message }]);
    try {
      const reply = await unwrap(
        api.POST("/api/v1/assistant/messages", {
          body: { organization_id: membership.organization_id, conversation_id: conversationId ?? null, text: message },
        }),
      );
      setConversationId(reply.conversation_id);
      // Une nouvelle proposition remplace les précédentes : elles ne sont plus actionnables à l'écran non plus.
      setTurns((previous) => [
        ...previous.map((turn) =>
          turn.who === "assistant" && turn.reply.status === "awaiting_approval" && reply.status === "awaiting_approval"
            ? { ...turn, reply: { ...turn.reply, status: "rejected" as const } }
            : turn,
        ),
        { key: crypto.randomUUID(), who: "assistant", reply },
      ]);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause : new ApiError(0, "ERROR", ""));
      setText(message); // rien n'est perdu : la demande revient dans le champ
    }
    setBusy(false);
    input.current?.focus();
  }

  async function decide(key: string, reply: Reply, decision: "approve" | "reject") {
    const first = reply.actions[0];
    if (!first || !reply.group) return;
    setError(undefined);
    // État « en cours » pendant l'appel ; « exécutée » seulement à la réponse du serveur.
    const update = (next: Reply) => setTurns((previous) => previous.map((turn) => (turn.key === key ? { key, who: "assistant", reply: next } : turn)));
    update({ ...reply, status: "executing" });
    try {
      update(
        await unwrap(
          api.POST("/api/v1/assistant/actions/{action_id}/decision", {
            params: { path: { action_id: first.id } },
            body: { decision, args_hash: reply.group.args_hash },
          }),
        ),
      );
    } catch (cause) {
      const failure = cause instanceof ApiError ? cause : new ApiError(0, "ERROR", "");
      const status = failure.code === "ACTION_EXPIRED" ? "expired" : failure.code === "APPROVAL_STALE" ? "rejected" : reply.status;
      update({ ...reply, status });
      setError(failure);
    }
  }

  const unavailable = error?.code === "ASSISTANT_UNAVAILABLE" || error?.code === "QUOTA_EXCEEDED";
  return (
    <>
      <PageTitle
        action={
          turns.length ? (
            <button
              type="button"
              className="button button-secondary"
              onClick={() => {
                setTurns([]);
                setConversationId(undefined);
                setError(undefined);
              }}
            >
              {t.assistant.newConversation}
            </button>
          ) : null
        }
      >
        {t.assistant.title}
      </PageTitle>
      <Alert kind="info">{t.assistant.aiNotice(name)}</Alert>
      <div className="chat" role="log" aria-live="polite" aria-label={t.assistant.title}>
        {turns.length === 0 ? <p className="muted">{t.assistant.empty}</p> : null}
        {turns.map((turn) =>
          turn.who === "user" ? (
            <div key={turn.key} className="bubble bubble-user">
              <p className="who">{t.assistant.you}</p>
              <p className="pre">{turn.text}</p>
            </div>
          ) : (
            <ReplyBubble
              key={turn.key}
              reply={turn.reply}
              zone={me.timezone}
              onDecide={(decision) => void decide(turn.key, turn.reply, decision)}
              onModify={() => {
                setHint(t.assistant.modifyHint);
                input.current?.focus();
              }}
            />
          ),
        )}
        {busy ? (
          <p className="muted" role="status">
            {t.assistant.thinking}
          </p>
        ) : null}
        <div ref={end} />
      </div>
      {unavailable ? (
        <div className="card" role="alert">
          <h2>{t.assistant.unavailableTitle}</h2>
          <p>{error?.code === "QUOTA_EXCEEDED" ? t.errors.QUOTA_EXCEEDED : t.assistant.unavailableText}</p>
          <div className="row">
            <Link className="button" href="/agenda">
              {t.assistant.formEvent}
            </Link>
            <Link className="button button-secondary" href="/missions/new">
              {t.assistant.formMission}
            </Link>
          </div>
        </div>
      ) : (
        <Alert>{error ? errorText(error) : ""}</Alert>
      )}
      <form className="composer card" onSubmit={send}>
        <Field label={t.assistant.inputLabel} help={hint || undefined}>
          {(props) => (
            <textarea
              {...props}
              ref={input}
              value={text}
              maxLength={2000}
              placeholder={t.assistant.placeholder}
              onChange={(event) => setText(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  event.currentTarget.form?.requestSubmit();
                }
              }}
            />
          )}
        </Field>
        <div className="row">
          <button type="submit" className="button" disabled={busy || !text.trim()}>
            {t.assistant.send}
          </button>
          <Dictation
            organizationId={membership.organization_id}
            disabled={busy}
            onText={(dictated) => {
              setText((previous) => (previous.trim() ? `${previous.trim()} ${dictated}` : dictated).slice(0, 2000));
              input.current?.focus();
            }}
          />
        </div>
      </form>
    </>
  );
}

function ReplyBubble({
  reply,
  zone,
  onDecide,
  onModify,
}: {
  reply: Reply;
  zone: string;
  onDecide: (decision: "approve" | "reject") => void;
  onModify: () => void;
}) {
  const awaiting = reply.status === "awaiting_approval";
  return (
    <div className={`bubble ${reply.actions.length ? "proposal" : ""}`}>
      <p className="who">
        {reply.assistant.name} <span className="badge badge-info">{t.assistant.aiBadge}</span>
        {reply.actions.length ? <Badge value={reply.status} labels={t.assistant.status} tone={toneOf(reply.status)} /> : null}
      </p>
      {reply.text ? <p className="pre">{reply.text}</p> : null}
      {reply.actions.length ? (
        <>
          <ol aria-label={t.assistant.proposal}>
            {reply.actions.map((action) => {
              const result = action.result as { type?: string; id?: string } | null;
              const href = action.state === "succeeded" && result?.type && result.id ? LINKS[result.type]?.(result.id) : undefined;
              return (
                <li key={action.id}>
                  {action.summary} {reply.status === "executing" ? null : <Badge value={action.state} labels={t.assistant.actionState} />}{" "}
                  {href && result?.type ? <Link href={href}>{t.assistant.openResult[result.type]}</Link> : null}
                </li>
              );
            })}
          </ol>
          {reply.conflicts.length ? <Alert kind="warning">{t.agenda.conflict(reply.conflicts.length)}</Alert> : null}
          {reply.warnings.length ? (
            <Alert kind="warning">
              {t.assistant.warnings} : {reply.warnings.join(" ")}
            </Alert>
          ) : null}
          {awaiting ? (
            <>
              <div className="row">
                <button type="button" className="button" onClick={() => onDecide("approve")}>
                  {t.assistant.confirm}
                </button>
                <button type="button" className="button button-secondary" onClick={onModify}>
                  {t.assistant.modify}
                </button>
                <button type="button" className="button button-danger" onClick={() => onDecide("reject")}>
                  {t.assistant.cancel}
                </button>
              </div>
              {reply.group ? <p className="muted small">{t.assistant.expires(time(reply.group.expires_at, zone))}</p> : null}
            </>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

function toneOf(status: Reply["status"]) {
  return { awaiting_approval: "waiting", executing: "info", executed: "success", failed: "danger", rejected: "neutral", expired: "neutral" }[
    status as string
  ];
}
