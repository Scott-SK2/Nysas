"use client";

import Link from "next/link";

import type { Schemas } from "@/api/client";
import { Badge } from "@/components/ui";
import { t } from "@/i18n";

/** Sans réponse, refus et retard sont trois étiquettes distinctes (US-08). */
export function MissionBadges({ mission }: { mission: Schemas["Mission"] }) {
  const response = mission.lead_response;
  return (
    <span className="row">
      <Badge value={mission.state ?? "draft"} labels={t.missionState} />
      {response && ["declined", "expired", "clarification", "reconfirm"].includes(response) ? <Badge value={response} labels={t.response} /> : null}
      {response === "pending" && mission.state === "awaiting_response" ? <Badge value="pending" labels={t.response} /> : null}
      {mission.overdue ? <Badge value="overdue" labels={{ overdue: t.missions.overdue }} tone="danger" /> : null}
    </span>
  );
}

export function MissionLine({ mission }: { mission: Schemas["Mission"] }) {
  return (
    <div className="row-between">
      <Link href={`/missions/${mission.id}`}>{mission.title}</Link>
      <MissionBadges mission={mission} />
    </div>
  );
}
