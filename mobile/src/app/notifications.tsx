import { type Href, useRouter } from "expo-router";
import { useState } from "react";
import { View } from "react-native";

import { api, type Schemas, unwrap } from "@/api/client";
import { t } from "@/i18n";
import { moment } from "@/lib/format";
import { useUser } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";
import { Badge, Button, Card, Empty, Muted, Resource, Row, Screen, styles, T, Toggle } from "@/ui/components";

function target(notification: Schemas["Notification"]): Href | undefined {
  if (notification.object_type === "mission" && notification.object_id) return `/missions/${notification.object_id}`;
  if (notification.kind.startsWith("assignment.")) {
    const missionId = (notification.payload as { mission_id?: string } | null)?.mission_id;
    return missionId ? `/missions/${missionId}` : "/requests";
  }
  if (notification.object_type === "event" || notification.object_type === "reminder") return "/agenda";
  return undefined;
}

export default function Notifications() {
  const { me } = useUser();
  const router = useRouter();
  const [unreadOnly, setUnreadOnly] = useState(false);
  const notifications = useQuery(() => unwrap(api.GET("/api/v1/notifications", { params: { query: unreadOnly ? { unread: true } : {} } })), [unreadOnly]);

  async function markRead(id: string) {
    await api.POST("/api/v1/notifications/{notification_id}/read", { params: { path: { notification_id: id } } }).catch(() => undefined);
    await notifications.reload();
  }

  return (
    <Screen onRefresh={notifications.reload}>
      <Toggle label={t.notifications.unreadOnly} value={unreadOnly} onChange={setUnreadOnly} />
      <Resource query={notifications}>
        {(page) =>
          page.results.length === 0 ? (
            <Empty>{t.notifications.empty}</Empty>
          ) : (
            <Card>
              {page.results.map((notification) => {
                const href = target(notification);
                const title = (notification.payload as { title?: string } | null)?.title;
                return (
                  <View key={notification.id} style={styles.item}>
                    {notification.read_at ? null : <Badge value="unread" labels={{ unread: t.notifications.unread }} tone="info" />}
                    <T style={styles.label}>{`${t.notifications.kind[notification.kind] ?? t.notifications.fallback}${title ? ` : ${title}` : ""}`}</T>
                    <Muted style={styles.small}>{moment(notification.created_at, me.timezone)}</Muted>
                    <Row>
                      {href ? (
                        <Button
                          kind="secondary"
                          label={t.notifications.open}
                          onPress={() => {
                            void markRead(notification.id);
                            router.push(href);
                          }}
                        />
                      ) : null}
                      {notification.read_at ? null : <Button kind="secondary" label={t.notifications.markRead} onPress={() => void markRead(notification.id)} />}
                    </Row>
                  </View>
                );
              })}
            </Card>
          )
        }
      </Resource>
    </Screen>
  );
}
