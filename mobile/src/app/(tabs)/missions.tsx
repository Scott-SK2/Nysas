import { useFocusEffect, useRouter } from "expo-router";
import { useCallback, useState } from "react";

import { api, unwrap } from "@/api/client";
import { t } from "@/i18n";
import { useUser } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";
import { Button, Card, Choice, Empty, Resource, Screen } from "@/ui/components";
import { MissionLine } from "@/ui/RequestCard";

const FILTERS = ["all", "awaiting_response", "in_progress", "in_review", "overdue"] as const;
type Filter = (typeof FILTERS)[number];

export default function Missions() {
  const { membership } = useUser();
  const router = useRouter();
  const [filter, setFilter] = useState<Filter>("all");
  const organization = membership?.organization_id;
  const missions = useQuery(
    () =>
      unwrap(
        api.GET("/api/v1/missions", {
          params: { query: { organization, ...(filter === "overdue" ? { overdue: true } : filter === "all" ? {} : { state: filter }) } },
        }),
      ),
    [organization, filter],
  );
  const reload = missions.reload;
  useFocusEffect(
    useCallback(() => {
      void reload();
    }, [reload]),
  );
  const canCreate = membership?.capabilities.includes("mission.create");

  return (
    <Screen onRefresh={missions.reload}>
      {canCreate ? <Button label={t.missions.create} onPress={() => router.push("/missions/new")} /> : null}
      <Choice
        label={t.missions.filterState}
        value={filter}
        onChange={setFilter}
        options={FILTERS.map((value) => ({ value, label: value === "all" ? t.mobile.all : value === "overdue" ? t.missions.overdue : (t.missionState[value] ?? value) }))}
      />
      <Resource query={missions}>
        {(page) => (page.results.length === 0 ? <Empty>{t.missions.empty}</Empty> : <Card>{page.results.map((mission) => <MissionLine key={mission.id} mission={mission} />)}</Card>)}
      </Resource>
    </Screen>
  );
}
