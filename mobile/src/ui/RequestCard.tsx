import { Link } from "expo-router";
import { useState } from "react";
import { View } from "react-native";

import { api, type Schemas, unwrap } from "@/api/client";
import { t } from "@/i18n";
import { moment } from "@/lib/format";
import { useUser } from "@/lib/session";

import { Badge, Button, Card, errorText, Field, Muted, Notice, Row, styles, T } from "./components";

type Answer = Schemas["AssignmentAnswerEnum"];

/** Une demande reçue : Accepter en un geste ; Refuser et Demander des précisions ouvrent un seul champ. */
export function RequestCard({ request, onAnswered }: { request: Schemas["PendingAssignment"]; onAnswered: (answer: Answer) => void }) {
  const { me } = useUser();
  const [mode, setMode] = useState<"declined" | "clarification">();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const mission = request.mission;

  async function answer(response: Answer) {
    setBusy(true);
    setError("");
    try {
      await unwrap(api.POST("/api/v1/assignments/{assignment_id}/responses", { params: { path: { assignment_id: request.id } }, body: { response, message: message || undefined } }));
      onAnswered(response);
    } catch (cause) {
      setError(errorText(cause));
      setBusy(false);
    }
  }

  return (
    <Card label={mission.title}>
      <View style={styles.between}>
        <Link href={`/missions/${mission.id}`} style={[styles.heading, styles.grow]} accessibilityRole="link">
          {mission.title}
        </Link>
        {request.response === "reconfirm" ? <Badge value="reconfirm" labels={t.response} /> : null}
      </View>
      <Muted>{t.requests.from(mission.requester.full_name)}</Muted>
      {request.response === "reconfirm" ? <Notice kind="warning">{t.requests.reconfirm}</Notice> : null}
      {mission.brief ? <T>{mission.brief}</T> : null}
      {mission.event ? <T>{`${moment(mission.event.start_at, me.timezone)}${mission.event.location ? `, ${mission.event.location}` : ""}`}</T> : null}
      {request.due_at ? <Muted>{t.requests.answerBefore(moment(request.due_at, me.timezone))}</Muted> : null}
      <Notice>{error}</Notice>
      {mode ? (
        <>
          <Field label={mode === "declined" ? t.requests.declineReason : t.requests.clarifyMessage} value={message} onChangeText={setMessage} multiline autoFocus />
          <Row>
            <Button label={t.common.send} disabled={busy || !message.trim()} onPress={() => void answer(mode)} />
            <Button kind="secondary" label={t.common.cancel} onPress={() => setMode(undefined)} />
          </Row>
        </>
      ) : (
        <Row>
          <Button label={t.requests.accept} accessibilityLabel={`${t.requests.accept} : ${mission.title}`} disabled={busy} onPress={() => void answer("accepted")} />
          <Button kind="secondary" label={t.requests.clarify} disabled={busy} onPress={() => setMode("clarification")} />
          <Button kind="danger" label={t.requests.decline} disabled={busy} onPress={() => setMode("declined")} />
        </Row>
      )}
    </Card>
  );
}

export function MissionBadges({ mission }: { mission: Schemas["Mission"] }) {
  const response = mission.lead_response;
  return (
    <Row>
      <Badge value={mission.state ?? "draft"} labels={t.missionState} />
      {response && ["declined", "expired", "clarification", "reconfirm"].includes(response) ? <Badge value={response} labels={t.response} /> : null}
      {response === "pending" && mission.state === "awaiting_response" ? <Badge value="pending" labels={t.response} /> : null}
      {mission.overdue ? <Badge value="overdue" labels={{ overdue: t.missions.overdue }} /> : null}
    </Row>
  );
}

export function MissionLine({ mission }: { mission: Schemas["Mission"] }) {
  return (
    <View style={styles.item}>
      <Link href={`/missions/${mission.id}`} style={styles.link} accessibilityRole="link">
        {mission.title}
      </Link>
      <MissionBadges mission={mission} />
    </View>
  );
}
