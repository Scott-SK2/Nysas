"use client";

import { useState } from "react";

import { api, type Schemas, unwrap } from "@/api/client";
import { Alert, Empty, Resource } from "@/components/states";
import { Field, Section } from "@/components/ui";
import { useAction } from "@/components/useAction";
import { t } from "@/i18n";
import type { Query } from "@/lib/useQuery";

type Team = Schemas["Team"];
type Member = Schemas["Membership"];

export function Teams({
  organizationId,
  teams,
  members,
  admin,
}: {
  organizationId: string;
  teams: Query<{ results: Team[] }>;
  members: Member[];
  admin: boolean;
}) {
  const { run, notice, busy } = useAction(teams.reload);
  const [name, setName] = useState("");
  const [partner, setPartner] = useState(false);

  return (
    <Section title={t.organization.teams}>
      {notice ? <Alert kind={notice.kind}>{notice.text}</Alert> : null}
      <Resource query={teams}>
        {(page) =>
          page.results.length === 0 ? (
            <Empty>{t.organization.teamsEmpty}</Empty>
          ) : (
            <ul className="list">
              {page.results.map((team) => (
                <li key={team.id}>
                  <TeamCard team={team} members={members} admin={admin} busy={busy} run={run} />
                </li>
              ))}
            </ul>
          )
        }
      </Resource>
      {admin ? (
        <form
          className="stack"
          style={{ marginTop: "1rem" }}
          onSubmit={(event) => {
            event.preventDefault();
            void run(() =>
              unwrap(
                api.POST("/api/v1/organizations/{organization_id}/teams", {
                  params: { path: { organization_id: organizationId } },
                  body: { name, is_partner: partner },
                }),
              ),
            ).then((ok) => {
              if (ok) {
                setName("");
                setPartner(false);
              }
            });
          }}
        >
          <h3>{t.organization.teamCreate}</h3>
          <Field label={t.organization.teamName}>{(props) => <input {...props} type="text" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
          <label className="check">
            <input type="checkbox" checked={partner} onChange={(e) => setPartner(e.target.checked)} />
            {t.organization.teamPartner}
          </label>
          <div>
            <button type="submit" className="button button-secondary" disabled={busy}>
              {t.common.create}
            </button>
          </div>
        </form>
      ) : null}
    </Section>
  );
}

function TeamCard({
  team,
  members,
  admin,
  busy,
  run,
}: {
  team: Team;
  members: Member[];
  admin: boolean;
  busy: boolean;
  run: (action: () => Promise<unknown>, success?: string) => Promise<boolean>;
}) {
  const [renaming, setRenaming] = useState<string>();
  const [adding, setAdding] = useState("");
  const path = { team_id: team.id };
  const outside = members.filter((m) => !team.members.some((x) => x.membership_id === m.id));
  const setMember = (membership_id: string, is_lead: boolean) =>
    run(() =>
      unwrap(api.PUT("/api/v1/teams/{team_id}/members/{membership_id}", { params: { path: { ...path, membership_id } }, body: { is_lead } })),
    );

  return (
    <div className="stack">
      <div className="row-between">
        {renaming === undefined ? (
          <h3>
            {team.name} {team.is_partner ? <span className="badge badge-neutral">{t.organization.partner}</span> : null}
          </h3>
        ) : (
          <form
            className="row"
            onSubmit={(event) => {
              event.preventDefault();
              void run(() => unwrap(api.PATCH("/api/v1/teams/{team_id}", { params: { path }, body: { name: renaming } }))).then(() => setRenaming(undefined));
            }}
          >
            <input type="text" aria-label={t.organization.teamName} required autoFocus value={renaming} onChange={(e) => setRenaming(e.target.value)} />
            <button type="submit" className="button">
              {t.common.save}
            </button>
            <button type="button" className="button button-secondary" onClick={() => setRenaming(undefined)}>
              {t.common.cancel}
            </button>
          </form>
        )}
        {admin && renaming === undefined ? (
          <div className="row">
            <button type="button" className="button button-secondary" onClick={() => setRenaming(team.name)}>
              {t.organization.teamRename}
            </button>
            <button
              type="button"
              className="button button-danger"
              disabled={busy}
              onClick={() => {
                if (window.confirm(t.organization.teamDeleteConfirm(team.name))) void run(() => unwrap(api.DELETE("/api/v1/teams/{team_id}", { params: { path } })));
              }}
            >
              {t.organization.teamDelete}
            </button>
          </div>
        ) : null}
      </div>
      {team.members.length === 0 ? (
        <p className="muted">{t.organization.teamEmpty}</p>
      ) : (
        <ul className="list">
          {team.members.map((member) => (
            <li key={member.membership_id} className="row-between">
              <span>
                {member.full_name} {member.is_lead ? <span className="badge badge-info">{t.organization.leadTag}</span> : null}
              </span>
              {admin ? (
                <span className="row">
                  <button type="button" className="button button-secondary" disabled={busy} onClick={() => void setMember(member.membership_id, !member.is_lead)}>
                    {member.is_lead ? t.organization.teamUnsetLead : t.organization.teamMakeLead}
                  </button>
                  <button
                    type="button"
                    className="button button-secondary"
                    disabled={busy}
                    onClick={() =>
                      void run(() =>
                        unwrap(
                          api.DELETE("/api/v1/teams/{team_id}/members/{membership_id}", { params: { path: { ...path, membership_id: member.membership_id } } }),
                        ),
                      )
                    }
                  >
                    {t.organization.teamRemove}
                  </button>
                </span>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      {admin && outside.length ? (
        <form
          className="row"
          onSubmit={(event) => {
            event.preventDefault();
            if (adding) void setMember(adding, false).then(() => setAdding(""));
          }}
        >
          <select aria-label={t.organization.teamAddMember(team.name)} value={adding} onChange={(e) => setAdding(e.target.value)} style={{ maxWidth: "20rem" }}>
            <option value="">{t.missions.choose}</option>
            {outside.map((m) => (
              <option key={m.id} value={m.id}>
                {m.user.full_name}
              </option>
            ))}
          </select>
          <button type="submit" className="button button-secondary" disabled={busy || !adding}>
            {t.common.add}
          </button>
        </form>
      ) : null}
    </div>
  );
}
