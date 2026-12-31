"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { api, type Schemas, unwrap } from "@/api/client";
import { Alert, errorText, Failure, Loading } from "@/components/states";
import { Field, PageTitle } from "@/components/ui";
import { t } from "@/i18n";
import { localToIso, moment } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";

export default function NewMissionPage() {
  const { me, membership } = useSession();
  const router = useRouter();
  const organization_id = membership?.organization_id ?? "";
  const path = { params: { path: { organization_id } } };
  const options = useQuery(
    async () => ({
      teams: (await unwrap(api.GET("/api/v1/organizations/{organization_id}/teams", path))).results,
      members: (await unwrap(api.GET("/api/v1/organizations/{organization_id}/members", path))).results,
      events: (await unwrap(api.GET("/api/v1/events", { params: { query: { organization: organization_id, from: new Date().toISOString() } } }))).results,
    }),
    [organization_id],
  );
  const [form, setForm] = useState({ title: "", brief: "", location: "", deliverables: "", due: "", priority: "normal", target: "", event: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (name: keyof typeof form) => (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
    setForm({ ...form, [name]: event.target.value });

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const [kind, id] = form.target.split(":");
    try {
      const mission = await unwrap(
        api.POST("/api/v1/missions", {
          body: {
            organization_id,
            title: form.title,
            brief: form.brief,
            location: form.location,
            deliverables: form.deliverables,
            priority: form.priority as Schemas["PriorityEnum"],
            due_at: form.due ? localToIso(form.due) : null,
            event_id: form.event || null,
            target: id ? (kind === "team" ? { team_id: id } : { membership_id: id }) : undefined,
            send: Boolean(id),
          },
        }),
      );
      router.push(`/missions/${mission.id}`);
    } catch (cause) {
      setError(errorText(cause));
      setBusy(false);
    }
  }

  if (options.error) return <Failure error={options.error} onRetry={() => void options.reload()} />;
  if (!options.data) return <Loading />;
  const { teams, members, events } = options.data;
  return (
    <>
      <PageTitle>{t.missions.create}</PageTitle>
      <form className="card stack" onSubmit={submit}>
        <Alert>{error}</Alert>
        <Field label={t.missions.formTitle}>{(props) => <input {...props} type="text" required maxLength={200} value={form.title} onChange={set("title")} />}</Field>
        <Field label={t.missions.brief} help={t.missions.briefHelp}>
          {(props) => <textarea {...props} required value={form.brief} onChange={set("brief")} />}
        </Field>
        <div className="grid-2">
          <Field label={t.missions.target}>
            {(props) => (
              <select {...props} value={form.target} onChange={set("target")}>
                <option value="">{t.missions.noTarget}</option>
                <optgroup label={t.missions.teams}>
                  {teams.map((team) => (
                    <option key={team.id} value={`team:${team.id}`}>
                      {team.name}
                    </option>
                  ))}
                </optgroup>
                <optgroup label={t.missions.people}>
                  {members
                    .filter((m) => m.id !== membership?.membership_id)
                    .map((m) => (
                      <option key={m.id} value={`member:${m.id}`}>
                        {m.user.full_name}
                      </option>
                    ))}
                </optgroup>
              </select>
            )}
          </Field>
          <Field label={t.missions.event} optional>
            {(props) => (
              <select {...props} value={form.event} onChange={set("event")}>
                <option value="">{t.missions.noEvent}</option>
                {events
                  .filter((e) => e.status !== "cancelled")
                  .map((e) => (
                    <option key={e.id} value={e.id}>
                      {e.title} ({moment(e.start_at, me.timezone)})
                    </option>
                  ))}
              </select>
            )}
          </Field>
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
            {form.target ? t.missions.sendNow : t.missions.saveDraft}
          </button>
        </div>
      </form>
    </>
  );
}
