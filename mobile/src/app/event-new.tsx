import { useRouter } from "expo-router";
import { useState } from "react";

import { api, unwrap } from "@/api/client";
import { t } from "@/i18n";
import { moment, parseLocal } from "@/lib/format";
import { useUser } from "@/lib/session";
import { Button, Card, errorText, Field, Notice, Screen, Toggle } from "@/ui/components";

export default function EventNew() {
  const { me, membership } = useUser();
  const router = useRouter();
  const [form, setForm] = useState({ title: "", start: "", end: "", location: "", description: "" });
  const [reminder, setReminder] = useState(false);
  const [error, setError] = useState("");
  const [created, setCreated] = useState<{ conflicts: number; suggestion?: string }>();
  const [busy, setBusy] = useState(false);
  const set = (name: keyof typeof form) => (value: string) => setForm((previous) => ({ ...previous, [name]: value }));

  async function submit() {
    const start_at = parseLocal(form.start);
    const end_at = parseLocal(form.end);
    if (!start_at || !end_at) return setError(t.mobile.dateInvalid);
    if (end_at <= start_at) return setError(t.agenda.endBeforeStart);
    setBusy(true);
    setError("");
    try {
      const result = await unwrap(
        api.POST("/api/v1/events", {
          body: { organization_id: membership?.organization_id ?? null, title: form.title, start_at, end_at, timezone: me.timezone, location: form.location, description: form.description },
        }),
      );
      // Le rappel est une seconde action : si elle échoue, l'événement existe quand même et l'erreur est dite.
      if (reminder) await unwrap(api.POST("/api/v1/reminders", { body: { event_id: result.event.id, day_before_time: "18:00" } })).catch((cause: unknown) => setError(errorText(cause)));
      setCreated({ conflicts: result.conflicts.length, suggestion: result.suggested_slot ? moment(result.suggested_slot.start_at, me.timezone) : undefined });
    } catch (cause) {
      setError(errorText(cause));
    }
    setBusy(false);
  }

  if (created) {
    return (
      <Screen>
        <Card>
          <Notice kind="success">{t.agenda.created}</Notice>
          <Notice>{error}</Notice>
          {created.conflicts ? <Notice kind="warning">{`${t.agenda.conflict(created.conflicts)}${created.suggestion ? ` ${t.agenda.suggestion(created.suggestion)}` : ""}`}</Notice> : null}
          <Button label={t.common.close} onPress={() => router.back()} />
        </Card>
      </Screen>
    );
  }
  return (
    <Screen>
      <Card>
        <Notice>{error}</Notice>
        <Field label={t.agenda.eventTitle} value={form.title} onChangeText={set("title")} maxLength={200} />
        <Field label={t.agenda.start} help={t.mobile.dateFormat} value={form.start} onChangeText={set("start")} placeholder="2027-05-20 14:00" autoCapitalize="none" />
        <Field label={t.agenda.end} help={t.mobile.dateFormat} value={form.end} onChangeText={set("end")} placeholder="2027-05-20 17:00" autoCapitalize="none" />
        <Field label={t.agenda.location} value={form.location} onChangeText={set("location")} />
        <Field label={t.agenda.description} value={form.description} onChangeText={set("description")} multiline />
        <Toggle label={t.agenda.reminder} value={reminder} onChange={setReminder} />
        <Button label={t.common.create} disabled={busy || !form.title.trim()} onPress={() => void submit()} />
      </Card>
    </Screen>
  );
}
