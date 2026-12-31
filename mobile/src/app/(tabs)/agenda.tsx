import { useFocusEffect, useRouter } from "expo-router";
import { useCallback } from "react";
import { View } from "react-native";

import { api, unwrap } from "@/api/client";
import { t } from "@/i18n";
import { addDays, day, dayKey, time } from "@/lib/format";
import { useUser } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";
import { Badge, Button, Card, Empty, Heading, Muted, Resource, Screen, styles, T } from "@/ui/components";

/** Les 30 prochains jours, regroupés par jour. Les vues semaine et mois sont sur le site web. */
export default function Agenda() {
  const { me, membership } = useUser();
  const router = useRouter();
  const organization = membership?.organization_id;
  const events = useQuery(async () => {
    const from = new Date();
    from.setHours(0, 0, 0, 0);
    const page = await unwrap(api.GET("/api/v1/events", { params: { query: { organization, from: from.toISOString(), to: addDays(from, 30).toISOString() } } }));
    const days = new Map<string, typeof page.results>();
    for (const event of [...page.results].sort((a, b) => a.start_at.localeCompare(b.start_at))) {
      const key = dayKey(event.start_at, me.timezone);
      days.set(key, [...(days.get(key) ?? []), event]);
    }
    return [...days.values()];
  }, [organization, me.timezone]);
  const reload = events.reload;
  useFocusEffect(
    useCallback(() => {
      void reload();
    }, [reload]),
  );

  return (
    <Screen onRefresh={events.reload}>
      <Button label={t.agenda.create} onPress={() => router.push("/event-new")} />
      <Heading>{t.mobile.upcoming}</Heading>
      <Resource query={events}>
        {(days) =>
          days.length === 0 ? (
            <Empty>{t.mobile.upcomingEmpty}</Empty>
          ) : (
            days.map((list) => (
              <Card key={list[0]!.id} label={day(list[0]!.start_at, me.timezone)}>
                <T style={styles.label}>{day(list[0]!.start_at, me.timezone)}</T>
                {list.map((event) => (
                  <View key={event.id} style={styles.item}>
                    <T style={styles.label}>{`${time(event.start_at, me.timezone)} – ${time(event.end_at, me.timezone)}`}</T>
                    <T>{event.title}</T>
                    {event.location ? <Muted>{event.location}</Muted> : null}
                    {event.status === "cancelled" ? <Badge value="cancelled" labels={{ cancelled: t.agenda.cancelled }} /> : null}
                  </View>
                ))}
              </Card>
            ))
          )
        }
      </Resource>
    </Screen>
  );
}
