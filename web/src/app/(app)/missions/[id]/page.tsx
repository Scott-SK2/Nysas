"use client";

import { useParams } from "next/navigation";
import { useState } from "react";

import { api, type Schemas, unwrap } from "@/api/client";
import { MissionFiles } from "@/components/MissionFiles";
import { MissionBadges } from "@/components/MissionLine";
import { Alert, Empty, errorText, Resource } from "@/components/states";
import { Badge, Field, PageTitle, Section } from "@/components/ui";
import { t } from "@/i18n";
import { isoToLocal, localToIso, moment } from "@/lib/format";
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
  const [editing, setEditing] = useState(false);
  const [done, setDone] = useState("");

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
        const manages = mine.includes("requester") || mine.includes("admin");
        const open = data.state !== "done" && data.state !== "cancelled";
        return (
          <>
            <PageTitle action={<MissionBadges mission={data} />}>{data.title}</PageTitle>
            <Alert>{error}</Alert>
            <Alert kind="success">{done}</Alert>
            {editing ? (
              <MissionForm
                mission={data}
                onClose={() => setEditing(false)}
                onSaved={(failure) => {
                  setEditing(false);
                  setError(failure ?? "");
                  setDone(failure ? "" : t.missions.updated);
                  void mission.reload();
                  void history.reload();
                }}
              />
            ) : null}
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
              {manages && open && !editing ? (
                <div>
                  <button type="button" className="button button-secondary" onClick={() => setEditing(true)}>
                    {t.missions.edit}
                  </button>
                </div>
              ) : null}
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
                        <span className="row">
                          <Badge value={assignment.response ?? "pending"} labels={t.response} />
                          {manages && open ? (
                            <button
                              type="button"
                              className="button button-secondary"
                              onClick={() => {
                                if (window.confirm(t.missions.removeConfirm(assignment.target_name)))
                                  void act(
                                    () => unwrap(api.DELETE("/api/v1/assignments/{assignment_id}", { params: { path: { assignment_id: assignment.id } } })),
                                    mission.reload,
                                  );
                              }}
                            >
                              {t.missions.removeAssignment}
                            </button>
                          ) : null}
                        </span>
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
              {manages && open ? (
                <AssignmentForm
                  mission={data}
                  onAdd={(body) => act(() => unwrap(api.POST("/api/v1/missions/{mission_id}/assignments", { ...path, body })), mission.reload)}
                />
              ) : null}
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

            <MissionFiles missionId={id} />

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

function AssignmentForm({ mission, onAdd }: { mission: Mission; onAdd: (body: Schemas["AssignmentCreateRequest"]) => Promise<unknown> }) {
  const path = { params: { path: { organization_id: mission.organization_id } } };
  const options = useQuery(
    async () => ({
      teams: (await unwrap(api.GET("/api/v1/organizations/{organization_id}/teams", path))).results,
      members: (await unwrap(api.GET("/api/v1/organizations/{organization_id}/members", path))).results,
    }),
    [mission.organization_id],
  );
  const [target, setTarget] = useState("");
  const [lead, setLead] = useState(false);
  if (!options.data) return null;
  return (
    <form
      className="stack"
      style={{ marginTop: "1rem" }}
      onSubmit={(event) => {
        event.preventDefault();
        const [kind, id] = target.split(":");
        if (!id) return;
        void onAdd({ ...(kind === "team" ? { team_id: id } : { membership_id: id }), is_lead_target: lead }).then(() => {
          setTarget("");
          setLead(false);
        });
      }}
    >
      <Field label={t.missions.addAssignment}>
        {(props) => (
          <select {...props} required value={target} onChange={(e) => setTarget(e.target.value)} style={{ maxWidth: "24rem" }}>
            <option value="">{t.missions.choose}</option>
            <optgroup label={t.missions.teams}>
              {options.data!.teams.map((team) => (
                <option key={team.id} value={`team:${team.id}`}>
                  {team.name}
                </option>
              ))}
            </optgroup>
            <optgroup label={t.missions.people}>
              {options.data!.members.map((m) => (
                <option key={m.id} value={`member:${m.id}`}>
                  {m.user.full_name}
                </option>
              ))}
            </optgroup>
          </select>
        )}
      </Field>
      <label className="check">
        <input type="checkbox" checked={lead} onChange={(e) => setLead(e.target.checked)} />
        {t.missions.asLead}
      </label>
      <div>
        <button type="submit" className="button button-secondary">
          {t.common.add}
        </button>
      </div>
    </form>
  );
}

function MissionForm({ mission, onClose, onSaved }: { mission: Mission; onClose: () => void; onSaved: (failure?: string) => void }) {
  const [form, setForm] = useState({
    title: mission.title,
    brief: mission.brief ?? "",
    location: mission.location ?? "",
    deliverables: mission.deliverables ?? "",
    due: mission.due_at ? isoToLocal(mission.due_at) : "",
    priority: mission.priority ?? "normal",
  });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (name: keyof typeof form) => (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
    setForm({ ...form, [name]: event.target.value });

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await unwrap(
        api.PATCH("/api/v1/missions/{mission_id}", {
          params: { path: { mission_id: mission.id } },
          body: {
            title: form.title,
            brief: form.brief,
            location: form.location,
            deliverables: form.deliverables,
            priority: form.priority as Schemas["PriorityEnum"],
            due_at: form.due ? localToIso(form.due) : null,
            version: mission.version ?? 1,
          },
        }),
      );
      onSaved();
    } catch (cause) {
      if ((cause as { code?: string }).code === "VERSION_CONFLICT") return onSaved(errorText(cause));
      setError(errorText(cause));
      setBusy(false);
    }
  }

  return (
    <form className="card stack" onSubmit={submit} aria-label={t.missions.editTitle}>
      <h2>{t.missions.editTitle}</h2>
      {mission.state === "confirmed" || mission.state === "in_progress" ? <Alert kind="warning">{t.missions.editWarning}</Alert> : null}
      <Alert>{error}</Alert>
      <Field label={t.missions.formTitle}>{(props) => <input {...props} type="text" required maxLength={200} value={form.title} onChange={set("title")} />}</Field>
      <Field label={t.missions.brief}>{(props) => <textarea {...props} required value={form.brief} onChange={set("brief")} />}</Field>
      <div className="grid-2">
        <Field label={t.missions.due} optional>
          {(props) => <input {...props} type="datetime-local" value={form.due} onChange={set("due")} />}
        </Field>
        <Field label={t.missions.priority}>
          {(props) => (
            <select {...props} value={form.priority} onChange={set("priority")}>
              {Object.entries(t.priority).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      <Field label={t.missions.location} optional>
        {(props) => <input {...props} type="text" value={form.location} onChange={set("location")} />}
      </Field>
      <Field label={t.missions.deliverables} optional>
        {(props) => <textarea {...props} value={form.deliverables} onChange={set("deliverables")} />}
      </Field>
      <div className="row">
        <button type="submit" className="button" disabled={busy}>
          {t.common.save}
        </button>
        <button type="button" className="button button-secondary" onClick={onClose}>
          {t.common.cancel}
        </button>
      </div>
    </form>
  );
}
