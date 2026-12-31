"use client";

import { useState } from "react";

import { api, unwrap } from "@/api/client";
import { RequestCard } from "@/components/RequestCard";
import { Alert, Empty, Resource } from "@/components/states";
import { PageTitle } from "@/components/ui";
import { t } from "@/i18n";
import { useQuery } from "@/lib/useQuery";

export default function RequestsPage() {
  const requests = useQuery(() => unwrap(api.GET("/api/v1/assignments")), []);
  const [done, setDone] = useState("");
  return (
    <>
      <PageTitle>{t.requests.title}</PageTitle>
      <p className="muted">{t.requests.intro}</p>
      <Alert kind="success">{done}</Alert>
      <Resource query={requests}>
        {(page) =>
          page.results.length === 0 ? (
            <Empty>{t.requests.empty}</Empty>
          ) : (
            <ul className="list">
              {page.results.map((request) => (
                <li key={request.id} className="card">
                  <RequestCard
                    request={request}
                    onAnswered={(answer) => {
                      setDone(t.requests.done[answer] ?? "");
                      void requests.reload();
                    }}
                  />
                </li>
              ))}
            </ul>
          )
        }
      </Resource>
    </>
  );
}
