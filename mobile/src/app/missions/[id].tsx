import { useLocalSearchParams } from "expo-router";
import { useState } from "react";
import { View } from "react-native";

import { api, type Schemas, unwrap } from "@/api/client";
import { t } from "@/i18n";
import { moment } from "@/lib/format";
import { isAdmin, useUser } from "@/lib/session";
import { useQuery } from "@/lib/useQuery";
import { Badge, Button, Card, Empty, errorText, Field, Muted, Notice, Resource, Row, Screen, Section, styles, T, Title, Toggle } from "@/ui/components";
import { MissionBadges } from "@/ui/RequestCard";

type Mission = Schemas["MissionDetail"];
type State = Schemas["MissionStateEnum"];
type Actor = "requester" | "lead" | "validator" | "admin";
type Transition = { from: State; to: State; who: Actor[]; reason?: boolean; label?: string };

// Miroir de la machine à états du serveur (cahier 6.1) : sert seulement à proposer les bons boutons.
// Le serveur reste seul juge : un bouton affiché à tort renvoie une erreur lisible.
const TRANSITIONS: Transition[] = [
  { from: "draft", to: "awaiting_response", who: ["requester"] },
  { from: "confirmed", to: "in_progress", who: ["lead"] },
  { from: "in_progress", to: "blocked", who: ["lead"], reason: true },
  { from: "blocked", to: "in_progress", who: ["lead", "requester"] },
  { from: "in_progress", to: "in_review", who: ["lead"] },
  { from: "in_review", to: "done", who: ["requester", "validator"] },
  { from: "in_review", to: "in_progress", who: ["requester", "validator"], reason: true, label: t.missions.corrections },
  { from: "done", to: "in_progress", who: ["requester"], reason: true, label: t.missions.reopen },
  ...(["draft", "awaiting_response", "confirmed", "in_progress", "blocked", "in_review"] as const).map((from) => ({ from, to: "cancelled" as const, who: ["requester", "admin"] as Actor[] })),
];

export default function MissionScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { me, membership } = useUser();
  const path = { params: { path: { mission_id: id } } };
  const mission = useQuery(() => unwrap(api.GET("/api/v1/missions/{mission_id}", path)), [id]);
  const comments = useQuery(() => unwrap(api.GET("/api/v1/missions/{mission_id}/comments", path)), [id]);
  const tasks = useQuery(() => unwrap(api.GET("/api/v1/missions/{mission_id}/tasks", path)), [id]);
  const files = useQuery(() => unwrap(api.GET("/api/v1/missions/{mission_id}/files", path)), [id]);
  const [error, setError] = useState("");
  const [pending, setPending] = useState<Transition>();
  const [reason, setReason] = useState("");
  const [comment, setComment] = useState("");
  const [task, setTask] = useState("");
  const [busy, setBusy] = useState(false);

  /** Lance une écriture, affiche son échec éventuel, puis relit l'état réel dans tous les cas. */
  async function act(action: () => Promise<unknown>, after: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    let ok = true;
    try {
      await action();
    } catch (cause) {
      ok = false;
      setError(errorText(cause));
    }
    await after();
    setBusy(false);
    return ok;
  }

  function roles(data: Mission): Actor[] {
    const mine: Actor[] = [];
    if (data.requester.id === me.id) mine.push("requester");
    if (data.validator?.id === me.id) mine.push("validator");
    if (data.lead?.membership_id === membership?.membership_id) mine.push("lead");
    if (isAdmin(membership)) mine.push("admin");
    return mine;
  }

  const transition = (data: Mission, to: State, why?: string) =>
    act(() => unwrap(api.POST("/api/v1/missions/{mission_id}/transitions", { ...path, body: { to, reason: why || null, version: data.version ?? 1 } })), mission.reload);

  return (
    <Screen onRefresh={() => Promise.all([mission.reload(), comments.reload(), tasks.reload(), files.reload()])}>
      <Resource query={mission}>
        {(data) => {
          const mine = roles(data);
          const available = TRANSITIONS.filter((item) => item.from === data.state && item.who.some((who) => mine.includes(who)));
          return (
            <>
              <Card>
                <Title>{data.title}</Title>
                <MissionBadges mission={data} />
                <Notice>{error}</Notice>
                {data.brief ? <T>{data.brief}</T> : null}
                <Muted>{`${t.missions.requester} : ${data.requester.full_name}`}</Muted>
                <Muted>{`${t.missions.lead} : ${data.lead?.full_name ?? t.missions.noLead}`}</Muted>
                {data.event ? <Muted>{`${t.missions.event} : ${data.event.title}, ${moment(data.event.start_at, me.timezone)}${data.event.location ? `, ${data.event.location}` : ""}`}</Muted> : null}
                {data.location ? <Muted>{`${t.missions.location} : ${data.location}`}</Muted> : null}
                <Muted>{`${t.missions.due} : ${data.due_at ? moment(data.due_at, me.timezone) : t.missions.noDue}`}</Muted>
                <Muted>{`${t.missions.priority} : ${t.priority[data.priority ?? "normal"]}`}</Muted>
                {data.deliverables ? <Muted>{`${t.missions.deliverables} : ${data.deliverables}`}</Muted> : null}
              </Card>

              {available.length ? (
                <Section title={t.missions.transitions}>
                  {pending ? (
                    <>
                      <Field label={t.missions.reason} value={reason} onChangeText={setReason} multiline autoFocus />
                      <Row>
                        <Button
                          label={pending.label ?? t.missions.to[pending.to] ?? pending.to}
                          disabled={busy || !reason.trim()}
                          onPress={() =>
                            void transition(data, pending.to, reason).then(() => {
                              setPending(undefined);
                              setReason("");
                            })
                          }
                        />
                        <Button kind="secondary" label={t.common.cancel} onPress={() => setPending(undefined)} />
                      </Row>
                    </>
                  ) : (
                    <Row>
                      {available.map((item) => (
                        <Button
                          key={`${item.to}-${item.label ?? ""}`}
                          kind={item.to === "cancelled" ? "danger" : "primary"}
                          label={item.label ?? t.missions.to[item.to] ?? item.to}
                          disabled={busy}
                          onPress={() => (item.reason || item.to === "cancelled" ? setPending({ ...item, reason: true }) : void transition(data, item.to))}
                        />
                      ))}
                    </Row>
                  )}
                </Section>
              ) : null}

              <Section title={t.missions.assignments}>
                {data.assignments.length === 0 ? <Empty>{t.missions.assignmentsEmpty}</Empty> : null}
                {(data.assignments as Schemas["Assignment"][]).map((item) => (
                  <View key={item.id} style={styles.item}>
                    <T>{item.target_name}</T>
                    <Badge value={item.response ?? "pending"} labels={t.response} />
                    {item.response_reason ? <Muted>{`${t.missions.reason} : ${item.response_reason}`}</Muted> : null}
                  </View>
                ))}
              </Section>
            </>
          );
        }}
      </Resource>

      <Section title={t.missions.tasks}>
        <Resource query={tasks}>
          {(page) => (
            <>
              {page.results.length === 0 ? <Empty>{t.missions.tasksEmpty}</Empty> : null}
              {page.results.map((item) => (
                <Toggle
                  key={item.id}
                  label={item.title}
                  value={Boolean(item.done)}
                  onChange={(done) => void act(() => unwrap(api.PATCH("/api/v1/tasks/{task_id}", { params: { path: { task_id: item.id } }, body: { done } })), tasks.reload)}
                />
              ))}
            </>
          )}
        </Resource>
        <Field label={t.missions.taskLabel} value={task} onChangeText={setTask} />
        <Button
          kind="secondary"
          label={t.common.add}
          disabled={busy || !task.trim()}
          onPress={() => void act(() => unwrap(api.POST("/api/v1/missions/{mission_id}/tasks", { ...path, body: { title: task } })), tasks.reload).then((ok) => ok && setTask(""))}
        />
      </Section>

      <Section title={t.missions.comments}>
        <Resource query={comments}>
          {(page) => (
            <>
              {page.results.length === 0 ? <Empty>{t.missions.commentsEmpty}</Empty> : null}
              {page.results.map((item) => (
                <View key={item.id} style={styles.item}>
                  <Muted style={styles.small}>{t.missions.historyBy(item.author.full_name, moment(item.created_at, me.timezone))}</Muted>
                  <T>{item.body}</T>
                </View>
              ))}
            </>
          )}
        </Resource>
        <Field label={t.missions.commentLabel} value={comment} onChangeText={setComment} multiline />
        <Button
          kind="secondary"
          label={t.common.send}
          disabled={busy || !comment.trim()}
          onPress={() => void act(() => unwrap(api.POST("/api/v1/missions/{mission_id}/comments", { ...path, body: { body: comment } })), comments.reload).then((ok) => ok && setComment(""))}
        />
      </Section>

      <Section title={t.missions.files}>
        <Resource query={files}>
          {(page) => (
            <>
              <T>{t.mobile.fileCount(page.results.length)}</T>
              {page.results.map((file) => (
                <View key={file.id} style={styles.item}>
                  <T>{file.name}</T>
                  <Badge value={file.scan_status ?? "pending"} labels={t.missions.scan} />
                </View>
              ))}
            </>
          )}
        </Resource>
        <Muted>{t.mobile.filesOnWeb}</Muted>
      </Section>
    </Screen>
  );
}
