"use client";

import { useMemo, useState } from "react";

import { api, type Schemas, unwrap } from "@/api/client";
import { Alert, Empty, errorText, Resource } from "@/components/states";
import { Badge, Field, PageTitle } from "@/components/ui";
import { t } from "@/i18n";
import { addDays, day, dayKey, localToIso, startOfDay, time } from "@/lib/format";
import { isAdmin, useSession } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";

type View = "day" | "week" | "month";
type Event = Schemas["Event"];

function period(view: View, anchor: Date): [Date, Date] {
  const start = startOfDay(anchor);
  if (view === "day") return [start, addDays(start, 1)];
  if (view === "week") {
    const monday = addDays(start, -((start.getDay() + 6) % 7));
    return [monday, addDays(monday, 7)];
  }
  return [new Date(start.getFullYear(), start.getMonth(), 1), new Date(start.getFullYear(), start.getMonth() + 1, 1)];
}

function shift(view: View, anchor: Date, direction: 1 | -1) {
  if (view === "month") return new Date(anchor.getFullYear(), anchor.getMonth() + direction, 1);
  return addDays(anchor, direction * (view === "week" ? 7 : 1));
}

export default function AgendaPage() {
  const { me, membership } = useSession();
  const [view, setView] = useState<View>("week");
  const [anchor, setAnchor] = useState(() => new Date());
  const [creating, setCreating] = useState(false);
  const [notice, setNotice] = useState<{ kind: "success" | "warning"; text: string }>();
  const [from, to] = useMemo(() => period(view, anchor), [view, anchor]);
  const organization = membership?.organization_id;

  const events = useQuery(
    () => unwrap(api.GET("/api/v1/events", { params: { query: { from: from.toISOString(), to: to.toISOString(), organization } } })),
    [from.getTime(), to.getTime(), organization],
  );

  const groups = useMemo(() => {
    const byDay = new Map<string, Event[]>();
    for (const event of events.data?.results ?? []) {
      const key = dayKey(event.start_at, me.timezone);
      byDay.set(key, [...(byDay.get(key) ?? []), event]);
    }
    return [...byDay.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [events.data, me.timezone]);

  async function act(action: () => Promise<unknown>) {
    setNotice(undefined);
    try {
      await action();
    } catch (cause) {
      setNotice({ kind: "warning", text: errorText(cause) });
    }
    await events.reload();
  }

  return (
    <>
      <PageTitle
        action={
          <button type="button" className="button" onClick={() => setCreating(true)}>
            {t.agenda.create}
          </button>
        }
      >
        {t.agenda.title}
      </PageTitle>
      {notice ? <Alert kind={notice.kind}>{notice.text}</Alert> : null}
      {creating && organization ? (
        <EventForm
          organizationId={organization}
          onClose={() => setCreating(false)}
          onCreated={(text, kind) => {
            setCreating(false);
            setNotice({ kind, text });
            void events.reload();
          }}
        />
      ) : null}
      <div className="row-between card">
        <div className="row" role="group" aria-label={t.agenda.view}>
          {(["day", "week", "month"] as const).map((option) => (
            <button
              key={option}
              type="button"
              className={`button ${view === option ? "" : "button-secondary"}`}
              aria-pressed={view === option}
              onClick={() => setView(option)}
            >
              {t.agenda[option]}
            </button>
          ))}
        </div>
        <div className="row">
          <button type="button" className="button button-secondary" aria-label={t.agenda.previous} onClick={() => setAnchor(shift(view, anchor, -1))}>
            ←
          </button>
          <button type="button" className="button button-secondary" onClick={() => setAnchor(new Date())}>
            {t.dates.today}
          </button>
          <button type="button" className="button button-secondary" aria-label={t.agenda.next} onClick={() => setAnchor(shift(view, anchor, 1))}>
            →
          </button>
        </div>
        <p aria-live="polite">
          {view === "day"
            ? day(from.toISOString(), me.timezone)
            : t.dates.allDayRange(day(from.toISOString(), me.timezone), day(addDays(to, -1).toISOString(), me.timezone))}
        </p>
      </div>
      <Resource query={events}>
        {() =>
          groups.length === 0 ? (
            <Empty>{t.agenda.empty}</Empty>
          ) : (
            groups.map(([key, items]) => (
              <section key={key} className="card day-group">
                <h2>{day(items[0]!.start_at, me.timezone)}</h2>
                <ul className="list">
                  {items.map((event) => {
                    const mine = event.participants.find((p) => p.membership_id === membership?.membership_id);
                    const canCancel = event.status !== "cancelled" && (event.owner_id === me.id || isAdmin(membership));
                    return (
                      <li key={event.id} className="row-between">
                        <div>
                          <p>
                            <strong>
                              {time(event.start_at, me.timezone)} – {time(event.end_at, me.timezone)}
                            </strong>{" "}
                            {event.title} {event.status === "cancelled" ? <Badge value="cancelled" labels={{ cancelled: t.agenda.cancelled }} /> : null}
                          </p>
                          <p className="muted">
                            {[event.location, event.participants.length ? `${t.agenda.with} ${event.participants.map((p) => p.name).join(", ")}` : ""]
                              .filter(Boolean)
                              .join(" · ")}
                          </p>
                          {mine && mine.response !== "pending" ? (
                            <p className="small">
                              {t.agenda.yourAnswer} : {t.response[mine.response ?? "pending"]}
                            </p>
                          ) : null}
                        </div>
                        <div className="row">
                          {mine && event.status !== "cancelled"
                            ? (["accepted", "declined"] as const).map((response) => (
                                <button
                                  key={response}
                                  type="button"
                                  className="button button-secondary"
                                  aria-pressed={mine.response === response}
                                  onClick={() =>
                                    void act(() =>
                                      unwrap(api.POST("/api/v1/events/{event_id}/responses", { params: { path: { event_id: event.id } }, body: { response } })),
                                    )
                                  }
                                >
                                  {response === "accepted" ? t.agenda.accept : t.agenda.decline}
                                </button>
                              ))
                            : null}
                          {canCancel ? (
                            <button
                              type="button"
                              className="button button-danger"
                              onClick={() => {
                                if (window.confirm(t.agenda.cancelConfirm))
                                  void act(() => unwrap(api.POST("/api/v1/events/{event_id}/cancel", { params: { path: { event_id: event.id } }, body: {} })));
                              }}
                            >
                              {t.agenda.cancelEvent}
                            </button>
                          ) : null}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              </section>
            ))
          )
        }
      </Resource>
    </>
  );
}

function EventForm({
  organizationId,
  onClose,
  onCreated,
}: {
  organizationId: string;
  onClose: () => void;
  onCreated: (text: string, kind: "success" | "warning") => void;
}) {
  const { me, membership } = useSession();
  const members = useQuery(
    () => unwrap(api.GET("/api/v1/organizations/{organization_id}/members", { params: { path: { organization_id: organizationId } } })),
    [organizationId],
  );
  const [form, setForm] = useState({ title: "", start: "", end: "", location: "", description: "" });
  const [participants, setParticipants] = useState<string[]>([]);
  const [reminder, setReminder] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (name: keyof typeof form) => (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setForm({ ...form, [name]: event.target.value });

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (new Date(form.end) <= new Date(form.start)) return setError(t.agenda.endBeforeStart);
    setBusy(true);
    setError("");
    try {
      const result = await unwrap(
        api.POST("/api/v1/events", {
          body: {
            organization_id: organizationId,
            title: form.title,
            start_at: localToIso(form.start),
            end_at: localToIso(form.end),
            timezone: me.timezone,
            location: form.location,
            description: form.description,
            participants: participants.map((membership_id) => ({ membership_id })),
          },
        }),
      );
      // Le rappel est une seconde écriture : s'il échoue, l'événement existe et l'erreur est dite.
      let reminderError = "";
      if (reminder) {
        await unwrap(api.POST("/api/v1/reminders", { body: { event_id: result.event.id, day_before_time: "18:00" } })).catch((cause) => {
          reminderError = errorText(cause);
        });
      }
      const parts = [t.agenda.created];
      if (result.conflicts.length) parts.push(t.agenda.conflict(result.conflicts.length));
      if (result.suggested_slot) {
        parts.push(t.agenda.suggestion(`${day(result.suggested_slot.start_at, me.timezone)}, ${time(result.suggested_slot.start_at, me.timezone)}`));
      }
      if (reminderError) parts.push(reminderError);
      onCreated(parts.join(" "), result.conflicts.length || reminderError ? "warning" : "success");
    } catch (cause) {
      setError(errorText(cause));
      setBusy(false);
    }
  }

  return (
    <form className="card stack" onSubmit={submit} aria-label={t.agenda.create}>
      <h2>{t.agenda.create}</h2>
      <Alert>{error}</Alert>
      <Field label={t.agenda.eventTitle}>{(props) => <input {...props} type="text" required maxLength={200} value={form.title} onChange={set("title")} />}</Field>
      <div className="grid-2">
        <Field label={t.agenda.start}>{(props) => <input {...props} type="datetime-local" required value={form.start} onChange={set("start")} />}</Field>
        <Field label={t.agenda.end}>{(props) => <input {...props} type="datetime-local" required value={form.end} onChange={set("end")} />}</Field>
      </div>
      <Field label={t.agenda.location} optional>
        {(props) => <input {...props} type="text" value={form.location} onChange={set("location")} />}
      </Field>
      <Field label={t.agenda.description} optional>
        {(props) => <textarea {...props} value={form.description} onChange={set("description")} />}
      </Field>
      {members.data && members.data.results.length > 1 ? (
        <fieldset>
          <legend>{t.agenda.participants}</legend>
          {members.data.results
            .filter((m) => m.id !== membership?.membership_id)
            .map((m) => (
              <label key={m.id} className="check">
                <input
                  type="checkbox"
                  checked={participants.includes(m.id)}
                  onChange={(e) => setParticipants(e.target.checked ? [...participants, m.id] : participants.filter((id) => id !== m.id))}
                />
                {m.user.full_name}
              </label>
            ))}
        </fieldset>
      ) : null}
      <label className="check">
        <input type="checkbox" checked={reminder} onChange={(e) => setReminder(e.target.checked)} />
        {t.agenda.reminder}
      </label>
      <div className="row">
        <button type="submit" className="button" disabled={busy}>
          {t.common.create}
        </button>
        <button type="button" className="button button-secondary" onClick={onClose}>
          {t.common.cancel}
        </button>
      </div>
    </form>
  );
}
