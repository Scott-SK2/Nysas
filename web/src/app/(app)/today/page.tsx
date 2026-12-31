"use client";

import Link from "next/link";

import { api, unwrap } from "@/api/client";
import { MissionLine } from "@/components/MissionLine";
import { Empty, Resource } from "@/components/states";
import { PageTitle, Section } from "@/components/ui";
import { t } from "@/i18n";
import { day, time } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";

export default function TodayPage() {
  const { me } = useSession();
  const today = useQuery(() => unwrap(api.GET("/api/v1/today")), []);
  return (
    <>
      <PageTitle>{t.today.title}</PageTitle>
      <Resource query={today}>
        {(data) => (
          <>
            <p className="muted">{day(`${data.date}T12:00:00Z`, "UTC")}</p>
            <Section title={t.today.events}>
              {data.events.length === 0 ? (
                <Empty>{t.today.eventsEmpty}</Empty>
              ) : (
                <ul className="list">
                  {data.events.map((event) => (
                    <li key={event.id}>
                      <strong>
                        {time(event.start_at, me.timezone)} – {time(event.end_at, me.timezone)}
                      </strong>{" "}
                      {event.title}
                      {event.location ? <span className="muted">, {event.location}</span> : null}
                    </li>
                  ))}
                </ul>
              )}
            </Section>
            <Section title={t.today.pending}>
              {data.pending_responses.length === 0 ? (
                <Empty>{t.today.pendingEmpty}</Empty>
              ) : (
                <ul className="list">
                  {data.pending_responses.map((request) => (
                    <li key={request.id} className="row-between">
                      <Link href={`/missions/${request.mission.id}`}>{request.mission.title}</Link>
                      <Link className="button button-secondary" href="/requests">
                        {t.today.answer}
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Section>
            <Section title={t.today.risk}>
              {data.missions_at_risk.length === 0 ? (
                <Empty>{t.today.riskEmpty}</Empty>
              ) : (
                <ul className="list">
                  {data.missions_at_risk.map((mission) => (
                    <li key={mission.id}>
                      <MissionLine mission={mission} />
                    </li>
                  ))}
                </ul>
              )}
            </Section>
            <Section title={t.today.decisions}>
              {data.decisions.length === 0 ? (
                <Empty>{t.today.decisionsEmpty}</Empty>
              ) : (
                <ul className="list">
                  {data.decisions.map((mission) => (
                    <li key={mission.id}>
                      <MissionLine mission={mission} />
                    </li>
                  ))}
                </ul>
              )}
            </Section>
          </>
        )}
      </Resource>
    </>
  );
}
