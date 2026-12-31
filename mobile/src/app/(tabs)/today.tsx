import { Link } from "expo-router";
import { View } from "react-native";

import { api, unwrap } from "@/api/client";
import { t } from "@/i18n";
import { day, time } from "@/lib/format";
import { useUser } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";
import { Empty, Muted, Resource, Screen, Section, styles, T } from "@/ui/components";
import { MissionLine } from "@/ui/RequestCard";

export default function Today() {
  const { me } = useUser();
  const today = useQuery(() => unwrap(api.GET("/api/v1/today")), []);
  return (
    <Screen onRefresh={today.reload}>
      <Resource query={today}>
        {(data) => (
          <>
            <Muted>{day(`${data.date}T12:00:00Z`, "UTC")}</Muted>
            <Section title={t.today.events}>
              {data.events.length === 0 ? <Empty>{t.today.eventsEmpty}</Empty> : null}
              {data.events.map((event) => (
                <View key={event.id} style={styles.item}>
                  <T style={styles.label}>{`${time(event.start_at, me.timezone)} – ${time(event.end_at, me.timezone)}`}</T>
                  <T>{event.location ? `${event.title}, ${event.location}` : event.title}</T>
                </View>
              ))}
            </Section>
            <Section title={t.today.pending}>
              {data.pending_responses.length === 0 ? <Empty>{t.today.pendingEmpty}</Empty> : null}
              {data.pending_responses.map((request) => (
                <View key={request.id} style={styles.item}>
                  <T>{request.mission.title}</T>
                  <Link href="/requests" style={styles.link} accessibilityRole="link">
                    {t.today.answer}
                  </Link>
                </View>
              ))}
            </Section>
            <Section title={t.today.risk}>
              {data.missions_at_risk.length === 0 ? <Empty>{t.today.riskEmpty}</Empty> : null}
              {data.missions_at_risk.map((mission) => (
                <MissionLine key={mission.id} mission={mission} />
              ))}
            </Section>
            <Section title={t.today.decisions}>
              {data.decisions.length === 0 ? <Empty>{t.today.decisionsEmpty}</Empty> : null}
              {data.decisions.map((mission) => (
                <MissionLine key={mission.id} mission={mission} />
              ))}
            </Section>
          </>
        )}
      </Resource>
    </Screen>
  );
}
