import { useEffect, useState } from "react";

import { api, type Schemas, unwrap } from "@/api/client";
import { t } from "@/i18n";
import { type PushState, registerPush } from "@/lib/push";
import { useUser } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";
import { Button, confirm, errorText, Field, Heading, Muted, Notice, Resource, Screen, Section, T, Toggle } from "@/ui/components";

type Message = { kind: "success" | "error"; text: string } | undefined;
type Preferences = Schemas["Preferences"];
type Channel = "push" | "email";

export default function Settings() {
  return (
    <Screen>
      <Profile />
      <PushSection />
      <NotificationPreferences />
      <Privacy />
    </Screen>
  );
}

function Profile() {
  const { me, reload } = useUser();
  const [profile, setProfile] = useState({ full_name: me.full_name, timezone: me.timezone });
  const [message, setMessage] = useState<Message>();
  async function save() {
    try {
      await unwrap(api.PATCH("/api/v1/me", { body: profile }));
      await reload();
      setMessage({ kind: "success", text: t.common.saved });
    } catch (cause) {
      setMessage({ kind: "error", text: errorText(cause) });
    }
  }
  return (
    <Section title={t.settings.profile}>
      <Notice kind={message?.kind}>{message?.text}</Notice>
      <Field label={t.settings.fullName} value={profile.full_name} onChangeText={(full_name) => setProfile({ ...profile, full_name })} autoComplete="name" />
      <Field label={t.settings.timezone} help={t.settings.timezoneHelp} value={profile.timezone} onChangeText={(timezone) => setProfile({ ...profile, timezone })} autoCapitalize="none" autoCorrect={false} />
      <Muted>{`${t.auth.email} : ${me.email}`}</Muted>
      <Muted>{me.mfa_enabled ? t.mfa.enabled : t.mfa.disabled}</Muted>
      <Button label={t.common.save} onPress={() => void save()} />
    </Section>
  );
}

/** Autorisation du téléphone, distincte des préférences par catégorie enregistrées sur le compte. */
function PushSection() {
  const [state, setState] = useState<PushState>();
  useEffect(() => {
    void registerPush(false).then(setState);
  }, []);
  const text = { on: t.mobile.pushOn, off: t.mobile.pushOff, denied: t.mobile.pushDenied, unavailable: t.mobile.pushUnavailable };
  return (
    <Section title={t.settings.channel.push ?? ""}>
      <T>{state ? text[state] : t.common.loading}</T>
      {state === "off" ? <Button kind="secondary" label={t.mobile.pushEnable} onPress={() => void registerPush(true).then(setState)} /> : null}
    </Section>
  );
}

function NotificationPreferences() {
  const query = useQuery(() => unwrap(api.GET("/api/v1/me/preferences")), []);
  const [draft, setDraft] = useState<Preferences>();
  const [message, setMessage] = useState<Message>();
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

  async function save() {
    if (!draft) return;
    try {
      const body = { ...draft, quiet_start: quiet ? draft.quiet_start : null, quiet_end: quiet ? draft.quiet_end : null };
      setDraft(await unwrap(api.PUT("/api/v1/me/preferences", { body })));
      setMessage({ kind: "success", text: t.common.saved });
    } catch (cause) {
      setMessage({ kind: "error", text: errorText(cause) });
    }
  }

  return (
    <Section title={t.settings.notifications}>
      <Resource query={query}>
        {() =>
          draft ? (
            <>
              <Notice kind={message?.kind}>{message?.text}</Notice>
              <Muted>{t.settings.notificationsIntro}</Muted>
              {(["push", "email"] as const).map((channel) => (
                <Section key={channel} title={t.settings.channel[channel] ?? channel}>
                  {(draft.categories ?? []).map((item) => (
                    <Toggle
                      key={item.category}
                      label={t.settings.channelFor(t.settings.channel[channel] ?? channel, t.settings.category[item.category] ?? item.category)}
                      value={item.channels.includes(channel)}
                      onChange={(on) => toggle(item.category, channel, on)}
                    />
                  ))}
                </Section>
              ))}
              <Heading>{t.settings.quiet}</Heading>
              <Toggle label={t.settings.quietEnabled} value={quiet} onChange={(on) => setDraft({ ...draft, quiet_start: on ? "22:00" : null, quiet_end: on ? "07:00" : null })} />
              {quiet ? (
                <>
                  <Field label={t.settings.quietStart} value={(draft.quiet_start ?? "").slice(0, 5)} onChangeText={(quiet_start) => setDraft({ ...draft, quiet_start })} placeholder="22:00" />
                  <Field label={t.settings.quietEnd} value={(draft.quiet_end ?? "").slice(0, 5)} onChangeText={(quiet_end) => setDraft({ ...draft, quiet_end })} placeholder="07:00" />
                </>
              ) : null}
              <Muted>{t.settings.quietHelp}</Muted>
              <Button label={t.common.save} onPress={() => void save()} />
            </>
          ) : null
        }
      </Resource>
    </Section>
  );
}

/** Export et suppression du compte depuis l'application (cahier 11.3, US-17). */
function Privacy() {
  const { me, signOut } = useUser();
  const [message, setMessage] = useState<Message>();
  const [confirming, setConfirming] = useState(false);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const owner = (me.owned_tenants ?? []).length > 0;

  async function run(action: () => Promise<unknown>, success: string) {
    setBusy(true);
    try {
      await action();
      setMessage({ kind: "success", text: success });
    } catch (cause) {
      const fields = (cause as { fields?: { password?: string[] } }).fields;
      setMessage({ kind: "error", text: fields?.password?.[0] ?? errorText(cause) });
      setBusy(false);
      return false;
    }
    setBusy(false);
    return true;
  }

  return (
    <>
      <Section title={t.settings.privacy}>
        <Notice kind={message?.kind}>{message?.text}</Notice>
        <T>{t.settings.exportIntro}</T>
        <Button kind="secondary" label={t.settings.exportButton} disabled={busy} onPress={() => void run(() => unwrap(api.POST("/api/v1/me/export")), t.settings.exportRequested(me.email))} />
      </Section>
      <Section title={t.settings.deleteTitle}>
        <T>{t.settings.deleteIntro}</T>
        {owner ? (
          <Notice kind="warning">{t.mobile.deleteTenant}</Notice>
        ) : confirming ? (
          <>
            <Field label={t.settings.deletePassword} value={password} onChangeText={setPassword} secureTextEntry autoComplete="current-password" />
            <Button
              kind="danger"
              label={t.settings.deleteConfirm}
              disabled={busy || !password}
              onPress={() =>
                confirm(`${t.settings.deleteTitle} ?`, () => {
                  // La session n'est fermée sur le téléphone qu'après la réponse du serveur.
                  void run(() => unwrap(api.DELETE("/api/v1/me", { body: { password } })), t.settings.deleteDone).then((ok) => {
                    if (ok) void signOut();
                  });
                })
              }
            />
            <Button kind="secondary" label={t.common.cancel} onPress={() => setConfirming(false)} />
          </>
        ) : (
          <Button kind="danger" label={t.settings.deleteButton} onPress={() => setConfirming(true)} />
        )}
      </Section>
    </>
  );
}
