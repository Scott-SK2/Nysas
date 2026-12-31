"use client";

import Link from "next/link";
import { useState } from "react";

import { api, type Schemas, unwrap } from "@/api/client";
import { Empty, Resource } from "@/components/states";
import { PageTitle } from "@/components/ui";
import { t } from "@/i18n";
import { moment } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";

function target(notification: Schemas["Notification"]): string | undefined {
  if (notification.object_type === "mission" && notification.object_id) return `/missions/${notification.object_id}`;
  if (notification.kind.startsWith("assignment.")) {
    const missionId = (notification.payload as { mission_id?: string } | null)?.mission_id;
    return missionId ? `/missions/${missionId}` : "/requests";
  }
  if (notification.object_type === "event" || notification.object_type === "reminder") return "/agenda";
  return undefined;
}

export default function NotificationsPage() {
  const { me } = useSession();
  const [unreadOnly, setUnreadOnly] = useState(false);
  const notifications = useQuery(
    () => unwrap(api.GET("/api/v1/notifications", { params: { query: unreadOnly ? { unread: true } : {} } })),
    [unreadOnly],
  );

  async function markRead(id: string) {
    await api.POST("/api/v1/notifications/{notification_id}/read", { params: { path: { notification_id: id } } });
    await notifications.reload();
  }

  return (
    <>
      <PageTitle>{t.notifications.title}</PageTitle>
      <label className="check">
        <input type="checkbox" checked={unreadOnly} onChange={(event) => setUnreadOnly(event.target.checked)} />
        {t.notifications.unreadOnly}
      </label>
      <Resource query={notifications}>
        {(page) =>
          page.results.length === 0 ? (
            <Empty>{t.notifications.empty}</Empty>
          ) : (
            <ul className="list card">
              {page.results.map((notification) => {
                const href = target(notification);
                const title = (notification.payload as { title?: string } | null)?.title;
                return (
                  <li key={notification.id} className="row-between">
                    <div>
                      <p>
                        {notification.read_at ? null : <span className="badge badge-info">{t.notifications.unread}</span>}{" "}
                        <strong>{t.notifications.kind[notification.kind] ?? t.notifications.fallback}</strong>
                        {title ? ` : ${title}` : ""}
                      </p>
                      <p className="muted small">{moment(notification.created_at, me.timezone)}</p>
                    </div>
                    <div className="row">
                      {href ? (
                        <Link className="button button-secondary" href={href} onClick={() => void markRead(notification.id)}>
                          {t.notifications.open}
                        </Link>
                      ) : null}
                      {notification.read_at ? null : (
                        <button type="button" className="button button-secondary" onClick={() => void markRead(notification.id)}>
                          {t.notifications.markRead}
                        </button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )
        }
      </Resource>
    </>
  );
}
