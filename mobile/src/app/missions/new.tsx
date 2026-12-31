import { useRouter } from "expo-router";
import { useState } from "react";

import { api, type Schemas, unwrap } from "@/api/client";
import { t } from "@/i18n";
import { parseLocal } from "@/lib/format";
import { useUser } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";
import { Button, Card, Choice, errorText, Field, Notice, Resource, Screen } from "@/ui/components";

const PRIORITIES = ["low", "normal", "high", "urgent"] as const;

export default function MissionNew() {
  const { me, membership } = useUser();
  const router = useRouter();
  const organization_id = membership?.organization_id ?? "";
  const path = { params: { path: { organization_id } } };
  const options = useQuery(async () => {
    const teams = (await unwrap(api.GET("/api/v1/organizations/{organization_id}/teams", path))).results;
    const members = (await unwrap(api.GET("/api/v1/organizations/{organization_id}/members", path))).results;
    return [
      { value: "", label: t.mobile.targetNone },
      ...teams.map((team) => ({ value: `team:${team.id}`, label: team.name })),
      ...members.filter((member) => member.status === "active" && member.user.id !== me.id).map((member) => ({ value: `member:${member.id}`, label: member.user.full_name })),
    ];
  }, [organization_id]);
  const [form, setForm] = useState({ title: "", brief: "", location: "", due: "" });
  const [priority, setPriority] = useState<Schemas["PriorityEnum"]>("normal");
  const [target, setTarget] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (name: keyof typeof form) => (value: string) => setForm((previous) => ({ ...previous, [name]: value }));

  async function submit() {
    const due_at = form.due.trim() ? parseLocal(form.due) : null;
    if (due_at === undefined) return setError(t.mobile.dateInvalid);
    setBusy(true);
    setError("");
    const [kind, id] = target.split(":");
    try {
      const mission = await unwrap(
        api.POST("/api/v1/missions", {
          body: {
            organization_id,
            title: form.title,
            brief: form.brief,
            location: form.location,
            priority,
            due_at,
            target: id ? (kind === "team" ? { team_id: id } : { membership_id: id }) : undefined,
            send: Boolean(id),
          },
        }),
      );
      router.replace(`/missions/${mission.id}`);
    } catch (cause) {
      setError(errorText(cause));
      setBusy(false);
    }
  }

  return (
    <Screen>
      <Card>
        <Notice>{error}</Notice>
        <Field label={t.missions.formTitle} value={form.title} onChangeText={set("title")} maxLength={200} />
        <Field label={t.missions.brief} help={t.missions.briefHelp} value={form.brief} onChangeText={set("brief")} multiline />
        <Field label={t.missions.location} value={form.location} onChangeText={set("location")} />
        <Field label={t.missions.due} help={t.mobile.dateFormat} value={form.due} onChangeText={set("due")} placeholder="2027-05-20 14:00" autoCapitalize="none" />
        <Choice label={t.missions.priority} value={priority} onChange={setPriority} options={PRIORITIES.map((value) => ({ value, label: t.priority[value] ?? value }))} />
        <Resource query={options}>{(list) => <Choice label={t.missions.target} value={target} onChange={setTarget} options={list} />}</Resource>
        <Button label={target ? t.missions.sendNow : t.missions.saveDraft} disabled={busy || !form.title.trim() || !form.brief.trim()} onPress={() => void submit()} />
      </Card>
    </Screen>
  );
}
