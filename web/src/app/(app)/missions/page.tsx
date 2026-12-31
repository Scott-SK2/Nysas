"use client";

import Link from "next/link";
import { useState } from "react";

import { api, type Schemas, unwrap } from "@/api/client";
import { MissionBadges } from "@/components/MissionLine";
import { Empty, Resource } from "@/components/states";
import { Field, PageTitle } from "@/components/ui";
import { t } from "@/i18n";
import { moment } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";

type State = Schemas["MissionStateEnum"];

export default function MissionsPage() {
  const { me, membership } = useSession();
  const [state, setState] = useState<State | "">("");
  const [overdue, setOverdue] = useState(false);
  const organization = membership?.organization_id;
  const missions = useQuery(
    () =>
      unwrap(
        api.GET("/api/v1/missions", { params: { query: { organization, state: state || undefined, overdue: overdue || undefined } } }),
      ),
    [organization, state, overdue],
  );
  const canCreate = membership && (membership.role !== "member" || membership.capabilities.includes("mission.create")) && membership.role !== "external";

  return (
    <>
      <PageTitle
        action={
          canCreate ? (
            <Link className="button" href="/missions/new">
              {t.missions.create}
            </Link>
          ) : null
        }
      >
        {t.missions.title}
      </PageTitle>
      <div className="card row">
        <Field label={t.missions.filterState}>
          {(props) => (
            <select {...props} value={state} onChange={(e) => setState(e.target.value as State | "")}>
              <option value="">{t.missions.filterAll}</option>
              {Object.entries(t.missionState).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          )}
        </Field>
        <label className="check">
          <input type="checkbox" checked={overdue} onChange={(e) => setOverdue(e.target.checked)} />
          {t.missions.filterOverdue}
        </label>
      </div>
      <Resource query={missions}>
        {(page) =>
          page.results.length === 0 ? (
            <Empty>{t.missions.empty}</Empty>
          ) : (
            <div className="card table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">{t.missions.colTitle}</th>
                    <th scope="col">{t.missions.colState}</th>
                    <th scope="col">{t.missions.colLead}</th>
                    <th scope="col">{t.missions.colDue}</th>
                  </tr>
                </thead>
                <tbody>
                  {page.results.map((mission) => (
                    <tr key={mission.id}>
                      <th scope="row">
                        <Link href={`/missions/${mission.id}`}>{mission.title}</Link>
                      </th>
                      <td>
                        <MissionBadges mission={mission} />
                      </td>
                      <td>{mission.lead?.full_name ?? t.missions.noLead}</td>
                      <td>{mission.due_at ? moment(mission.due_at, me.timezone) : t.missions.noDue}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        }
      </Resource>
    </>
  );
}
