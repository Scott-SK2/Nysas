"use client";

import { useEffect, useState } from "react";

import { api, type Schemas, unwrap } from "@/api/client";
import { Alert, Resource } from "@/components/states";
import { Field, Section } from "@/components/ui";
import { useAction } from "@/components/useAction";
import { t } from "@/i18n";
import { useQuery } from "@/lib/useQuery";

type Preferences = Schemas["Preferences"];
type Channel = "push" | "email";
const CHANNELS: Channel[] = ["push", "email"];

/** Canaux par catégorie et plage silencieuse (9.2). La notification interne existe toujours. */
export function NotificationPreferences() {
  const query = useQuery(() => unwrap(api.GET("/api/v1/me/preferences")), []);
  const { run, notice, busy } = useAction(query.reload);
  const [draft, setDraft] = useState<Preferences>();
  useEffect(() => {
    setDraft(query.data);
  }, [query.data]);

  const quiet = Boolean(draft?.quiet_start && draft.quiet_end);
  const toggle = (category: string, channel: Channel, on: boolean) =>
    setDraft((previous) => ({
      ...previous,
      categories: (previous?.categories ?? []).map((item) =>
        item.category === category ? { ...item, channels: on ? [...new Set([...item.channels, channel])] : item.channels.filter((c) => c !== channel) } : item,
      ),
    }));

  return (
    <Section title={t.settings.notifications}>
      <Resource query={query}>
        {() =>
          draft ? (
            <form
              className="stack"
              onSubmit={(event) => {
                event.preventDefault();
                const body = { ...draft, quiet_start: quiet ? draft.quiet_start : null, quiet_end: quiet ? draft.quiet_end : null };
                void run(() => unwrap(api.PUT("/api/v1/me/preferences", { body })), t.common.saved);
              }}
            >
              {notice ? <Alert kind={notice.kind}>{notice.text}</Alert> : null}
              <p>{t.settings.notificationsIntro}</p>
              {CHANNELS.map((channel) => (
                <fieldset key={channel}>
                  <legend>{t.settings.channel[channel]}</legend>
                  {(draft.categories ?? []).map((item) => (
                    <label key={item.category} className="check">
                      <input type="checkbox" checked={item.channels.includes(channel)} onChange={(event) => toggle(item.category, channel, event.target.checked)} />
                      {t.settings.category[item.category]}
                    </label>
                  ))}
                </fieldset>
              ))}
              <fieldset>
                <legend>{t.settings.quiet}</legend>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={quiet}
                    onChange={(event) => setDraft({ ...draft, quiet_start: event.target.checked ? "22:00" : null, quiet_end: event.target.checked ? "07:00" : null })}
                  />
                  {t.settings.quietEnabled}
                </label>
                {quiet ? (
                  <div className="grid-2">
                    <Field label={t.settings.quietStart}>
                      {(props) => <input {...props} type="time" required value={(draft.quiet_start ?? "").slice(0, 5)} onChange={(e) => setDraft({ ...draft, quiet_start: e.target.value })} />}
                    </Field>
                    <Field label={t.settings.quietEnd}>
                      {(props) => <input {...props} type="time" required value={(draft.quiet_end ?? "").slice(0, 5)} onChange={(e) => setDraft({ ...draft, quiet_end: e.target.value })} />}
                    </Field>
                  </div>
                ) : null}
                <p className="muted small">{t.settings.quietHelp}</p>
              </fieldset>
              <div>
                <button type="submit" className="button" disabled={busy}>
                  {t.common.save}
                </button>
              </div>
            </form>
          ) : null
        }
      </Resource>
    </Section>
  );
}
