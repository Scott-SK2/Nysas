"use client";

import { useState } from "react";

import { api, type Schemas, unwrap } from "@/api/client";
import { Contacts } from "@/components/organization/Contacts";
import { Members } from "@/components/organization/Members";
import { Teams } from "@/components/organization/Teams";
import { Alert, Empty, errorText, Resource } from "@/components/states";
import { useAction } from "@/components/useAction";
import { Field, PageTitle, Section } from "@/components/ui";
import { t } from "@/i18n";
import { day } from "@/lib/format";
import { isAdmin, useSession } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";

type Role = Schemas["RoleEnum"];

export default function OrganizationPage() {
  const { me, membership } = useSession();
  const organization_id = membership?.organization_id ?? "";
  const admin = isAdmin(membership);
  const path = { params: { path: { organization_id } } };
  const members = useQuery(() => unwrap(api.GET("/api/v1/organizations/{organization_id}/members", path)), [organization_id]);
  const teams = useQuery(() => unwrap(api.GET("/api/v1/organizations/{organization_id}/teams", path)), [organization_id]);
  const invitations = useQuery(
    () => (admin ? unwrap(api.GET("/api/v1/organizations/{organization_id}/invitations", path)) : Promise.resolve(undefined)),
    [organization_id, admin],
  );
  const [form, setForm] = useState<{ email: string; role: Role; team: string }>({ email: "", role: "member", team: "" });
  const [notice, setNotice] = useState<{ kind: "success" | "error"; text: string }>();

  async function invite(event: React.FormEvent) {
    event.preventDefault();
    setNotice(undefined);
    try {
      await unwrap(
        api.POST("/api/v1/organizations/{organization_id}/invitations", { ...path, body: { email: form.email, role: form.role, team_id: form.team || null } }),
      );
      setForm({ email: "", role: "member", team: "" });
      setNotice({ kind: "success", text: t.organization.invited });
    } catch (cause) {
      setNotice({ kind: "error", text: errorText(cause) });
    }
    await invitations.reload();
  }

  async function revoke(id: string) {
    await api.DELETE("/api/v1/invitations/{invitation_id}", { params: { path: { invitation_id: id } } });
    await invitations.reload();
  }

  return (
    <>
      <PageTitle>{membership?.organization_name ?? t.organization.title}</PageTitle>
      <Members members={members} admin={admin} onChange={() => Promise.all([members.reload(), teams.reload()])} />
      <Teams organizationId={organization_id} teams={teams} members={members.data?.results ?? []} admin={admin} />
      {membership?.role === "external" ? null : <Contacts organizationId={organization_id} />}
      {admin ? <AssistantCap organizationId={organization_id} /> : null}
      {admin ? (
        <Section title={t.organization.invite}>
          {notice ? <Alert kind={notice.kind}>{notice.text}</Alert> : null}
          <form className="stack" onSubmit={invite}>
            <div className="grid-2">
              <Field label={t.organization.email}>
                {(props) => <input {...props} type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />}
              </Field>
              <Field label={t.organization.role}>
                {(props) => (
                  <select {...props} value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>
                    {(["org_admin", "team_lead", "member", "external"] as const).map((role) => (
                      <option key={role} value={role}>
                        {t.role[role]}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
              <Field label={t.organization.team} optional>
                {(props) => (
                  <select {...props} value={form.team} onChange={(e) => setForm({ ...form, team: e.target.value })}>
                    <option value="">{t.organization.noTeam}</option>
                    {(teams.data?.results ?? []).map((team) => (
                      <option key={team.id} value={team.id}>
                        {team.name}
                      </option>
                    ))}
                  </select>
                )}
              </Field>
            </div>
            <div>
              <button type="submit" className="button">
                {t.organization.inviteSubmit}
              </button>
            </div>
          </form>
          <h3 style={{ marginTop: "1.25rem" }}>{t.organization.invitations}</h3>
          <Resource query={invitations}>
            {(page) => {
              const waiting = (page?.results ?? []).filter((invitation) => invitation.status === "pending");
              return waiting.length === 0 ? (
                <Empty>{t.organization.invitationsEmpty}</Empty>
              ) : (
                <ul className="list">
                  {waiting.map((invitation) => (
                    <li key={invitation.id} className="row-between">
                      <span>
                        {invitation.email}, {t.role[invitation.role]}{" "}
                        <span className="muted">({t.organization.expires(day(invitation.expires_at, me.timezone))})</span>
                      </span>
                      <button type="button" className="button button-danger" onClick={() => void revoke(invitation.id)}>
                        {t.organization.revoke}
                      </button>
                    </li>
                  ))}
                </ul>
              );
            }}
          </Resource>
        </Section>
      ) : null}
    </>
  );
}

/** Plafond d'autonomie de l'assistant pour toute l'organisation : le plus strict l'emporte sur le réglage de chacun. */
function AssistantCap({ organizationId }: { organizationId: string }) {
  const organization = useQuery(
    async () => (await unwrap(api.GET("/api/v1/organizations"))).results.find((o) => o.id === organizationId),
    [organizationId],
  );
  const { run, notice, busy } = useAction(organization.reload);
  return (
    <Section title={t.organization.assistantSection}>
      {notice ? <Alert kind={notice.kind}>{notice.text}</Alert> : null}
      <Resource query={organization}>
        {(data) => (
          <Field label={t.organization.maxAutonomy}>
            {(props) => (
              <select
                {...props}
                disabled={busy}
                value={data?.assistant_max_autonomy_level ?? 1}
                onChange={(event) =>
                  void run(
                    () =>
                      unwrap(
                        api.PATCH("/api/v1/organizations/{organization_id}", {
                          params: { path: { organization_id: organizationId } },
                          body: { assistant_max_autonomy_level: Number(event.target.value) },
                        }),
                      ),
                    t.common.saved,
                  )
                }
              >
                <option value={1}>{t.organization.maxLevel1}</option>
                <option value={2}>{t.organization.maxLevel2}</option>
              </select>
            )}
          </Field>
        )}
      </Resource>
    </Section>
  );
}
