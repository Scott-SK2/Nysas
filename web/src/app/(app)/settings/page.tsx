"use client";

import { useEffect, useState } from "react";

import { api, type Schemas, unwrap } from "@/api/client";
import { MfaSetup } from "@/components/MfaSetup";
import { NotificationPreferences } from "@/components/settings/NotificationPreferences";
import { PrivacySettings } from "@/components/settings/PrivacySettings";
import { Alert, errorText, Resource } from "@/components/states";
import { Field, PageTitle, Section } from "@/components/ui";
import { t } from "@/i18n";
import { useSession } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";

type Notice = { kind: "success" | "error"; text: string } | undefined;

export default function SettingsPage() {
  const { me, membership, reload } = useSession();
  const [profile, setProfile] = useState({ full_name: me.full_name, timezone: me.timezone });
  const [profileNotice, setProfileNotice] = useState<Notice>();
  const [enrolling, setEnrolling] = useState(false);

  async function saveProfile(event: React.FormEvent) {
    event.preventDefault();
    try {
      await unwrap(api.PATCH("/api/v1/me", { body: profile }));
      await reload();
      setProfileNotice({ kind: "success", text: t.common.saved });
    } catch (cause) {
      setProfileNotice({ kind: "error", text: errorText(cause) });
    }
  }

  return (
    <>
      <PageTitle>{t.settings.title}</PageTitle>
      <Section title={t.settings.profile}>
        <form className="stack" onSubmit={saveProfile}>
          {profileNotice ? <Alert kind={profileNotice.kind}>{profileNotice.text}</Alert> : null}
          <div className="grid-2">
            <Field label={t.settings.fullName}>
              {(props) => (
                <input {...props} type="text" autoComplete="name" required value={profile.full_name} onChange={(e) => setProfile({ ...profile, full_name: e.target.value })} />
              )}
            </Field>
            <Field label={t.settings.timezone} help={t.settings.timezoneHelp}>
              {(props) => <input {...props} type="text" required value={profile.timezone} onChange={(e) => setProfile({ ...profile, timezone: e.target.value })} />}
            </Field>
          </div>
          <p className="muted">
            {t.auth.email} : {me.email} · {t.settings.language} : {t.settings.french}
          </p>
          <div>
            <button type="submit" className="button">
              {t.common.save}
            </button>
          </div>
        </form>
      </Section>
      <Section title={t.settings.security}>
        {me.mfa_enabled ? (
          <p>{t.mfa.enabled}</p>
        ) : enrolling ? (
          <MfaSetup
            onDone={() => {
              setEnrolling(false);
              void reload();
            }}
          />
        ) : (
          <div className="stack">
            <p>{t.mfa.disabled}</p>
            <div>
              <button type="button" className="button button-secondary" onClick={() => setEnrolling(true)}>
                {t.mfa.enable}
              </button>
            </div>
          </div>
        )}
      </Section>
      {membership?.can_use_assistant ? <AssistantSettings organizationId={membership.organization_id} /> : null}
      <NotificationPreferences />
      <PrivacySettings />
    </>
  );
}

function AssistantSettings({ organizationId }: { organizationId: string }) {
  const query = useQuery(
    async () => ({
      profile: await unwrap(api.GET("/api/v1/assistant/profile")),
      organization: (await unwrap(api.GET("/api/v1/organizations"))).results.find((o) => o.id === organizationId),
    }),
    [organizationId],
  );
  const [draft, setDraft] = useState<Schemas["Profile"]>();
  const [notice, setNotice] = useState<Notice>();
  useEffect(() => {
    setDraft(query.data?.profile);
  }, [query.data]);

  const auto = (tool: string) => draft?.rules?.some((rule) => rule.organization_id === organizationId && rule.tool === tool && rule.auto_execute) ?? false;
  const toggle = (tool: string, auto_execute: boolean) =>
    setDraft((previous) => ({
      ...previous,
      rules: [...(previous?.rules ?? []).filter((r) => !(r.organization_id === organizationId && r.tool === tool)), { organization_id: organizationId, tool, auto_execute }],
    }));

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!draft) return;
    try {
      await unwrap(api.PUT("/api/v1/assistant/profile", { body: draft }));
      await query.reload();
      setNotice({ kind: "success", text: t.common.saved });
    } catch (cause) {
      setNotice({ kind: "error", text: errorText(cause) });
    }
  }

  return (
    <Section title={t.settings.assistant}>
      <Resource query={query}>
        {({ organization }) =>
          draft ? (
            <form className="stack" onSubmit={save}>
              {notice ? <Alert kind={notice.kind}>{notice.text}</Alert> : null}
              <Field label={t.settings.assistantName}>
                {(props) => (
                  <input {...props} type="text" required maxLength={40} value={draft.display_name ?? ""} onChange={(e) => setDraft({ ...draft, display_name: e.target.value })} />
                )}
              </Field>
              <fieldset>
                <legend>{t.settings.autonomy}</legend>
                {[1, 2].map((level) => (
                  <label key={level} className="check">
                    <input type="radio" name="autonomy" checked={(draft.autonomy_level ?? 1) === level} onChange={() => setDraft({ ...draft, autonomy_level: level })} />
                    {level === 1 ? t.settings.level1 : t.settings.level2}
                  </label>
                ))}
              </fieldset>
              {draft.autonomy_level === 2 ? (
                <fieldset>
                  <legend>{t.settings.rules}</legend>
                  {(organization?.assistant_max_autonomy_level ?? 1) < 2 ? <Alert kind="warning">{t.settings.orgCap}</Alert> : null}
                  {Object.entries(t.settings.tool).map(([tool, label]) => (
                    <label key={tool} className="check">
                      <input type="checkbox" checked={auto(tool)} onChange={(e) => toggle(tool, e.target.checked)} />
                      {label}
                    </label>
                  ))}
                  <p className="muted small">{t.settings.rulesHelp}</p>
                </fieldset>
              ) : null}
              <div>
                <button type="submit" className="button">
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
