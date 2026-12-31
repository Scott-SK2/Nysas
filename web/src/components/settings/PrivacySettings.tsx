"use client";

import { useState } from "react";

import { api, unwrap } from "@/api/client";
import { Alert, errorText, Resource } from "@/components/states";
import { Field, Section } from "@/components/ui";
import { useAction } from "@/components/useAction";
import { t } from "@/i18n";
import { useSession } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";

/** Export des données et suppression du compte (US-17). */
export function PrivacySettings() {
  const { me, reload } = useSession();
  const { run, notice, busy } = useAction(reload);
  const [confirming, setConfirming] = useState(false);
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const tenants = me.owned_tenants ?? [];

  async function remove(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    try {
      await unwrap(api.DELETE("/api/v1/me", { body: { password } }));
    } catch (cause) {
      const fields = (cause as { fields?: { password?: string[] } }).fields;
      setError(fields?.password?.[0] ?? errorText(cause));
      return;
    }
    window.alert(t.settings.deleteDone);
    window.location.assign("/auth");
  }

  return (
    <>
      <Section title={t.settings.privacy}>
        <div className="stack">
          {notice ? <Alert kind={notice.kind}>{notice.text}</Alert> : null}
          <p>{t.settings.exportIntro}</p>
          <div>
            <button type="button" className="button button-secondary" disabled={busy} onClick={() => void run(() => unwrap(api.POST("/api/v1/me/export")), t.settings.exportRequested(me.email))}>
              {t.settings.exportButton}
            </button>
          </div>
        </div>
      </Section>
      <Section title={t.settings.deleteTitle}>
        <div className="stack">
          <p>{t.settings.deleteIntro}</p>
          {tenants.map((tenant) => (
            <TenantExit key={tenant.id} tenant={tenant} run={run} busy={busy} />
          ))}
          {tenants.length ? null : confirming ? (
            <form className="stack" onSubmit={remove}>
              <Alert>{error}</Alert>
              <Field label={t.settings.deletePassword}>
                {(props) => <input {...props} type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />}
              </Field>
              <div className="row">
                <button type="submit" className="button button-danger">
                  {t.settings.deleteConfirm}
                </button>
                <button type="button" className="button button-secondary" onClick={() => setConfirming(false)}>
                  {t.common.cancel}
                </button>
              </div>
            </form>
          ) : (
            <div>
              <button type="button" className="button button-danger" onClick={() => setConfirming(true)}>
                {t.settings.deleteButton}
              </button>
            </div>
          )}
        </div>
      </Section>
    </>
  );
}

type Run = (action: () => Promise<unknown>, success?: string) => Promise<boolean>;

/** Un propriétaire transfère ou ferme son espace client avant de partir (11.3). */
function TenantExit({ tenant, run, busy }: { tenant: { id: string; name: string }; run: Run; busy: boolean }) {
  const { me } = useSession();
  const [target, setTarget] = useState("");
  const admins = useQuery(async () => {
    const organizations = (await unwrap(api.GET("/api/v1/organizations"))).results.filter((o) => o.tenant_id === tenant.id);
    const lists = await Promise.all(organizations.map((o) => unwrap(api.GET("/api/v1/organizations/{organization_id}/members", { params: { path: { organization_id: o.id } } }))));
    const found = new Map<string, { membership_id: string; name: string }>();
    for (const list of lists) {
      for (const member of list.results) {
        if (member.role === "org_admin" && member.status === "active" && member.user.id !== me.id && !found.has(member.user.id)) {
          found.set(member.user.id, { membership_id: member.id, name: member.user.full_name });
        }
      }
    }
    return [...found.values()];
  }, [tenant.id]);
  const path = { params: { path: { tenant_id: tenant.id } } };

  return (
    <div className="card stack">
      <Alert kind="warning">{t.settings.ownerIntro(tenant.name)}</Alert>
      <Resource query={admins}>
        {(list) =>
          list.length === 0 ? (
            <p className="muted">{t.settings.transferNone}</p>
          ) : (
            <form
              className="stack"
              onSubmit={(event) => {
                event.preventDefault();
                const chosen = list.find((admin) => admin.membership_id === target);
                if (chosen && window.confirm(t.settings.transferConfirm(chosen.name))) {
                  void run(() => unwrap(api.POST("/api/v1/tenants/{tenant_id}/transfer", { ...path, body: { membership_id: chosen.membership_id } })), t.settings.transferDone);
                }
              }}
            >
              <Field label={t.settings.transferTo}>
                {(props) => (
                  <select {...props} required value={target} onChange={(e) => setTarget(e.target.value)}>
                    <option value="">{t.missions.choose}</option>
                    {list.map((admin) => (
                      <option key={admin.membership_id} value={admin.membership_id}>
                        {admin.name}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
              <div>
                <button type="submit" className="button button-secondary" disabled={busy}>
                  {t.settings.transferButton}
                </button>
              </div>
            </form>
          )
        }
      </Resource>
      <div>
        <button
          type="button"
          className="button button-danger"
          disabled={busy}
          onClick={() => {
            if (window.confirm(t.settings.closeConfirm(tenant.name))) void run(() => unwrap(api.POST("/api/v1/tenants/{tenant_id}/close", path)), t.settings.closeDone);
          }}
        >
          {t.settings.closeButton}
        </button>
      </div>
    </div>
  );
}
