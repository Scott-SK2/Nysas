"use client";

import { api, type Schemas, unwrap } from "@/api/client";
import { Alert, Resource } from "@/components/states";
import { Section } from "@/components/ui";
import { useAction } from "@/components/useAction";
import { t } from "@/i18n";
import { useSession } from "@/lib/session";
import type { Query } from "@/lib/useQuery";

type Role = Schemas["RoleEnum"];
type Member = Schemas["Membership"];

// Droits qu'un administrateur peut accorder en plus du rôle (cahier 4.2). Le serveur refuse tout autre droit.
const DELEGABLE: Record<Role, string[]> = {
  owner: [],
  org_admin: ["org.create"],
  team_lead: ["member.invite", "member.revoke", "data.export"],
  member: ["event.create", "mission.create"],
  external: [],
};
const ASSIGNABLE: Role[] = ["org_admin", "team_lead", "member", "external"];

export function Members({ members, admin, onChange }: { members: Query<{ results: Member[] }>; admin: boolean; onChange: () => Promise<unknown> }) {
  const { me } = useSession();
  const { run, notice, busy } = useAction(onChange);

  return (
    <Section title={t.organization.members}>
      {notice ? <Alert kind={notice.kind}>{notice.text}</Alert> : null}
      <Resource query={members}>
        {(page) => (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">{t.organization.name}</th>
                  <th scope="col">{t.organization.role}</th>
                  {admin ? <th scope="col">{t.organization.rights}</th> : null}
                  {admin ? <th scope="col">{t.organization.actions}</th> : null}
                </tr>
              </thead>
              <tbody>
                {page.results.map((member) => {
                  const path = { params: { path: { membership_id: member.id } } };
                  const self = member.user.id === me.id;
                  const editable = admin && !self && member.role !== "owner";
                  const name = member.user.full_name;
                  return (
                    <tr key={member.id}>
                      <th scope="row">
                        {name} {self ? <span className="muted">({t.organization.you})</span> : null}
                        <br />
                        <span className="muted small">{member.user.email}</span>
                      </th>
                      <td>
                        {editable ? (
                          <select
                            aria-label={t.organization.roleOf(name)}
                            value={member.role}
                            disabled={busy}
                            onChange={(event) =>
                              void run(
                                () => unwrap(api.PATCH("/api/v1/memberships/{membership_id}", { ...path, body: { role: event.target.value as Role } })),
                                t.organization.roleChanged,
                              )
                            }
                          >
                            {ASSIGNABLE.map((role) => (
                              <option key={role} value={role}>
                                {t.role[role]}
                              </option>
                            ))}
                          </select>
                        ) : (
                          t.role[member.role]
                        )}
                      </td>
                      {admin ? (
                        <td>
                          {editable && DELEGABLE[member.role].length
                            ? DELEGABLE[member.role].map((capability) => (
                                <label key={capability} className="check">
                                  <input
                                    type="checkbox"
                                    disabled={busy}
                                    checked={member.capabilities.includes(capability)}
                                    onChange={(event) => {
                                      const granted = DELEGABLE[member.role].filter((c) =>
                                        c === capability ? event.target.checked : member.capabilities.includes(c),
                                      );
                                      void run(
                                        () => unwrap(api.PUT("/api/v1/memberships/{membership_id}/capabilities", { ...path, body: { capabilities: granted } })),
                                        t.common.saved,
                                      );
                                    }}
                                  />
                                  {t.organization.capability[capability] ?? capability}
                                </label>
                              ))
                            : null}
                        </td>
                      ) : null}
                      {admin ? (
                        <td>
                          {editable ? (
                            <button
                              type="button"
                              className="button button-danger"
                              disabled={busy}
                              onClick={() => {
                                if (window.confirm(t.organization.revokeConfirm(name)))
                                  void run(() => unwrap(api.DELETE("/api/v1/memberships/{membership_id}", path)), t.organization.revoked);
                              }}
                            >
                              {t.organization.revokeMember}
                            </button>
                          ) : null}
                        </td>
                      ) : null}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Resource>
    </Section>
  );
}
