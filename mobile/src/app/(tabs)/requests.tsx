import { useState } from "react";

import { api, unwrap } from "@/api/client";
import { t } from "@/i18n";
import { useQuery } from "@/lib/useQuery";
import { Empty, Muted, Notice, Resource, Screen } from "@/ui/components";
import { RequestCard } from "@/ui/RequestCard";

export default function Requests() {
  const requests = useQuery(() => unwrap(api.GET("/api/v1/assignments")), []);
  const [done, setDone] = useState("");
  return (
    <Screen onRefresh={requests.reload}>
      <Muted>{t.requests.intro}</Muted>
      <Notice kind="success">{done}</Notice>
      <Resource query={requests}>
        {(page) =>
          page.results.length === 0 ? (
            <Empty>{t.requests.empty}</Empty>
          ) : (
            page.results.map((request) => (
              <RequestCard
                key={request.id}
                request={request}
                onAnswered={(answer) => {
                  // Le message n'apparaît qu'après la réponse du serveur.
                  setDone(t.requests.done[answer] ?? "");
                  void requests.reload();
                }}
              />
            ))
          )
        }
      </Resource>
    </Screen>
  );
}
