"use client";

import { useParams } from "next/navigation";
import { useState } from "react";

import { api, type Schemas, unwrap } from "@/api/client";
import { MissionBadges } from "@/components/MissionLine";
import { Alert, Empty, errorText, Resource } from "@/components/states";
import { Badge, Field, PageTitle, Section } from "@/components/ui";
import { t } from "@/i18n";
import { moment } from "@/lib/format";
import { isAdmin, useSession } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";

type Mission = Schemas["MissionDetail"];
type State = Schemas["MissionStateEnum"];
type Actor = "requester" | "lead" | "validator" | "admin";

// Miroir de la machine à états du serveur (cahier 6.1) : sert seulement à proposer les bons boutons.
// Le serveur reste seul juge : un bouton affiché à tort renvoie une erreur lisible.
const TRANSITIONS: { from: State; to: State; who: Actor[]; reason?: boolean; label?: string }[] = [
  { from: "draft", to: "awaiting_response", who: ["requester"] },
  { from: "confirmed", to: "in_progress", who: ["lead"] },
  { from: "in_progress", to: "blocked", who: ["lead"], reason: true },
  { from: "blocked", to: "in_progress", who: ["lead", "requester"] },
  { from: "in_progress", to: "in_review", who: ["lead"] },
  { from: "in_review", to: "done", who: ["requester", "validator"] },
  { from: "in_review", to: "in_progress", who: ["requester", "validator"], reason: true, label: t.missions.corrections },
  { from: "done", to: "in_progress", who: ["requester"], reason: true, label: t.missions.reopen },
  ...(["draft", "awaiting_response", "confirmed", "in_progress", "blocked", "in_review"] as const).map((from) => ({
    from,
    to: "cancelled" as const,
    who: ["requester", "admin"] as Actor[],
  })),
];

export default function MissionPage() {
  const { id } = useParams<{ id: string }>();
  const { me, membership } = useSession();
  const path = { params: { path: { mission_id: id } } };
  const mission = useQuery(() => unwrap(api.GET("/api/v1/missions/{mission_id}", path)), [id]);
  const comments = useQuery(() => unwrap(api.GET("/api/v1/missions/{mission_id}/comments", path)), [id]);
  const tasks = useQuery(() => unwrap(api.GET("/api/v1/missions/{mission_id}/tasks", path)), [id]);
  const history = useQuery(() => unwrap(api.GET("/api/v1/missions/{mission_id}/history", path)), [id]);
  const [error, setError] = useState("");
  const [pending, setPending] = useState<(typeof TRANSITIONS)[number]>();
  const [reason, setReason] = useState("");
  const [comment, setComment] = useState("");
  const [task, setTask] = useState("");

  async function act(action: () => Promise<unknown>, after: () => Promise<unknown>) {
    setError("");
    try {
      await action();
    } catch (cause) {
      setError(errorText(cause));
    }
    await Promise.all([after(), history.reload()]);
  }

  function roles(data: Mission): Actor[] {
    const mine: Actor[] = [];
    if (data.requester.id === me.id) mine.push("requester");
    if (data.validator?.id === me.id) mine.push("validator");
    if (data.lead?.membership_id === membership?.membership_id) mine.push("lead");
    if (isAdmin(membership)) mine.push("admin");
    return mine;
  }

  const transition = (data: Mission, to: State, why?: string) =>
    act(
      () => unwrap(api.POST("/api/v1/missions/{mission_id}/transitions", { ...path, body: { to, reason: why || null, version: data.version ?? 1 } })),
      mission.reload,
    ).then(() => {
      setPending(undefined);
      setReason("");
    });

  return (
    <Resource query={mission}>
      {(data) => {
        const mine = roles(data);
        const available = TRANSITIONS.filter((x) => x.from === data.state && x.who.some((who) => mine.includes(who)));
        const assignments = data.assignments as Schemas["Assignment"][];
        return (
          <>
            <PageTitle action={<MissionBadges mission={data} />}>{data.title}</PageTitle>
            <Alert>{error}</Alert>
            <section className="card stack">
              {data.brief ? <p className="pre">{data.brief}</p> : null}
              <dl className="facts">
                <dt>{t.missions.requester}</dt>
                <dd>{data.requester.full_name}</dd>
                <dt>{t.missions.lead}</dt>
                <dd>{data.lead?.full_name ?? t.missions.noLead}</dd>
                {data.event ? (
                  <>
                    <dt>{t.missions.event}</dt>
                    <dd>
                      {data.event.title}, {moment(data.event.start_at, me.timezone)}
                      {data.event.location ? `, ${data.event.location}` : ""}
                    </dd>
                  </>
                ) : null}
                {data.location ? (
                  <>
                    <dt>{t.missions.location}</dt>
                    <dd>{data.location}</dd>
                  </>
                ) : null}
                <dt>{t.missions.due}</dt>
                <dd>{data.due_at ? moment(data.due_at, me.timezone) : t.missions.noDue}</dd>
                <dt>{t.missions.priority}</dt>
                <dd>{t.priority[data.priority ?? "normal"]}</dd>
                {data.deliverables ? (
                  <>
                    <dt>{t.missions.deliverables}</dt>
                    <dd className="pre">{data.deliverables}</dd>
                  </>
                ) : null}
              </dl>
            </section>

            {available.length ? (
              <Section title={t.missions.transitions}>
                {pending ? (
                  <form
                    className="stack"
                    onSubmit={(event) => {
                      event.preventDefault();
                      void transition(data, pending.to, reason);
                    }}
                  >
                    <Field label={t.missions.reason}>
                      {(props) => <textarea {...props} required autoFocus value={reason} onChange={(e) => setReason(e.target.value)} />}
                    </Field>
                    <div className="row">
                      <button type="submit" className="button">
                        {pending.label ?? t.missions.to[pending.to]}
                      </button>
                      <button type="button" className="button button-secondary" onClick={() => setPending(undefined)}>
                        {t.common.cancel}
                      </button>
                    </div>
                  </form>
                ) : (
                  <div className="row">
                    {available.map((option) => (
                      <button
                        key={`${option.to}-${option.label ?? ""}`}
                        type="button"
                        className={`button ${option.to === "cancelled" ? "button-danger" : option.reason ? "button-secondary" : ""}`}
                        onClick={() => (option.reason ? setPending(option) : void transition(data, option.to))}
                      >
                        {option.label ?? t.missions.to[option.to]}
                      </button>
                    ))}
                  </div>
                )}
              </Section>
            ) : null}

            <Section title={t.missions.assignments}>
              {assignments.length === 0 ? (
                <Empty>{t.missions.assignmentsEmpty}</Empty>
              ) : (
                <ul className="list">
                  {assignments.map((assignment) => (
                    <li key={assignment.id}>
                      <div className="row-between">
                        <span>{assignment.target_name}</span>
                        <Badge value={assignment.response ?? "pending"} labels={t.response} />
                      </div>
                      {assignment.response_reason ? (
                        <p className="muted">
                          {t.missions.reason} : {assignment.response_reason}
                        </p>
                      ) : null}
                      {assignment.response === "pending" && assignment.due_at ? (
                        <p className="muted small">
                          {t.missions.responseDue} {moment(assignment.due_at, me.timezone)}
                        </p>
                      ) : null}
                    </li>
                  ))}
                </ul>
              )}
            </Section>

            <Section title={t.missions.tasks}>
              <Resource query={tasks}>
                {(list) =>
                  list.results.length === 0 ? (
                    <Empty>{t.missions.tasksEmpty}</Empty>
                  ) : (
                    <ul className="list">
                      {list.results.map((item) => (
                        <li key={item.id}>
                          <label className="check">
                            <input
                              type="checkbox"
                              checked={item.done ?? false}
                              onChange={(event) =>
                                void act(
                                  () => unwrap(api.PATCH("/api/v1/tasks/{task_id}", { params: { path: { task_id: item.id } }, body: { done: event.target.checked } })),
                                  tasks.reload,
                                )
                              }
                            />
                            {item.title}
                          </label>
                        </li>
                      ))}
                    </ul>
                  )
                }
              </Resource>
              <form
                className="row"
                onSubmit={(event) => {
                  event.preventDefault();
                  void act(() => unwrap(api.POST("/api/v1/missions/{mission_id}/tasks", { ...path, body: { title: task } })), tasks.reload).then(() => setTask(""));
                }}
              >
                <Field label={t.missions.taskLabel}>{(props) => <input {...props} type="text" required value={task} onChange={(e) => setTask(e.target.value)} />}</Field>
                <button type="submit" className="button button-secondary">
                  {t.common.add}
                </button>
              </form>
            </Section>

            <Section title={t.missions.comments}>
              <Resource query={comments}>
                {(page) =>
                  page.results.length === 0 ? (
                    <Empty>{t.missions.commentsEmpty}</Empty>
                  ) : (
                    <ul className="list">
                      {page.results.map((item) => (
                        <li key={item.id}>
                          <p className="muted small">{t.missions.historyBy(item.author.full_name, moment(item.created_at, me.timezone))}</p>
                          <p className="pre">{item.body}</p>
                        </li>
                      ))}
                    </ul>
                  )
                }
              </Resource>
              <form
                className="stack"
                onSubmit={(event) => {
                  event.preventDefault();
                  void act(() => unwrap(api.POST("/api/v1/missions/{mission_id}/comments", { ...path, body: { body: comment } })), comments.reload).then(() =>
                    setComment(""),
                  );
                }}
              >
                <Field label={t.missions.commentLabel}>{(props) => <textarea {...props} required value={comment} onChange={(e) => setComment(e.target.value)} />}</Field>
                <div>
                  <button type="submit" className="button button-secondary">
                    {t.common.send}
                  </button>
                </div>
              </form>
            </Section>

            <Section title={t.missions.history}>
              <Resource query={history}>
                {(page) => (
                  <ol className="list">
                    {page.results.map((entry) => {
                      const changes = (entry.changes ?? {}) as { state?: string | string[]; response?: string; reason?: string };
                      const state = Array.isArray(changes.state) ? changes.state[1] : undefined;
                      return (
                        <li key={entry.id}>
                          <p>
                            {t.missions.historyAction[entry.action] ?? t.missions.historyFallback}
                            {state ? ` : ${t.missionState[state] ?? state}` : ""}
                            {changes.response ? ` : ${t.response[changes.response] ?? changes.response}` : ""}
                            {changes.reason ? ` (${changes.reason})` : ""}
                          </p>
                          <p className="muted small">
                            {t.missions.historyBy(entry.actor_name ?? t.missions.system, moment(entry.created_at, me.timezone))}
                            {entry.via === "assistant" ? `, ${t.missions.viaAssistant}` : ""}
                          </p>
                        </li>
                      );
                    })}
                  </ol>
                )}
              </Resource>
            </Section>
          </>
        );
      }}
    </Resource>
  );
}
