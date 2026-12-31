import * as Crypto from "expo-crypto";
import { Link } from "expo-router";
import { useRef, useState } from "react";
import { KeyboardAvoidingView, Platform, ScrollView, View } from "react-native";

import { api, ApiError, type Schemas, unwrap } from "@/api/client";
import { t } from "@/i18n";
import { time } from "@/lib/format";
import { useUser } from "@/lib/session";
import { Badge, Button, Card, errorText, Field, Muted, Notice, Row, styles, T } from "@/ui/components";
import { Dictation } from "@/ui/Dictation";
import { color, space } from "@/ui/theme";

type Reply = Schemas["AssistantReply"];
type Turn = { key: string; who: "user"; text: string } | { key: string; who: "assistant"; reply: Reply };

const STATUS_TONE: Record<string, string> = { awaiting_approval: "waiting", executing: "info", executed: "success", failed: "danger", rejected: "neutral", expired: "neutral" };

export default function Assistant() {
  const { me, membership } = useUser();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [conversationId, setConversationId] = useState<string>();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError>();
  const [hint, setHint] = useState("");
  const scroll = useRef<React.ComponentRef<typeof ScrollView>>(null);
  const name = turns.find((turn) => turn.who === "assistant")?.reply.assistant.name ?? "Nyota";

  if (!membership?.can_use_assistant) {
    return (
      <View style={[styles.screen, styles.screenContent]}>
        <Notice>{t.assistant.notAllowed}</Notice>
      </View>
    );
  }
  const organizationId = membership.organization_id;

  async function send() {
    const message = text.trim();
    if (!message || busy) return;
    setBusy(true);
    setError(undefined);
    setHint("");
    setText("");
    setTurns((previous) => [...previous, { key: Crypto.randomUUID(), who: "user", text: message }]);
    try {
      const reply = await unwrap(api.POST("/api/v1/assistant/messages", { body: { organization_id: organizationId, conversation_id: conversationId ?? null, text: message } }));
      setConversationId(reply.conversation_id);
      // Une nouvelle proposition remplace les précédentes : elles ne sont plus actionnables à l'écran non plus.
      setTurns((previous) => [
        ...previous.map((turn) =>
          turn.who === "assistant" && turn.reply.status === "awaiting_approval" && reply.status === "awaiting_approval" ? { ...turn, reply: { ...turn.reply, status: "rejected" as const } } : turn,
        ),
        { key: Crypto.randomUUID(), who: "assistant", reply },
      ]);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause : new ApiError(0, "ERROR", ""));
      setText(message); // rien n'est perdu : la demande revient dans le champ
    }
    setBusy(false);
  }

  async function decide(key: string, reply: Reply, decision: "approve" | "reject") {
    const first = reply.actions[0];
    if (!first || !reply.group) return;
    setError(undefined);
    // État « en cours » pendant l'appel ; « exécutée » seulement à la réponse du serveur.
    const update = (next: Reply) => setTurns((previous) => previous.map((turn) => (turn.key === key ? { key, who: "assistant", reply: next } : turn)));
    update({ ...reply, status: "executing" });
    try {
      update(await unwrap(api.POST("/api/v1/assistant/actions/{action_id}/decision", { params: { path: { action_id: first.id } }, body: { decision, args_hash: reply.group.args_hash } })));
    } catch (cause) {
      const failure = cause instanceof ApiError ? cause : new ApiError(0, "ERROR", "");
      update({ ...reply, status: failure.code === "ACTION_EXPIRED" ? "expired" : failure.code === "APPROVAL_STALE" ? "rejected" : reply.status });
      setError(failure);
    }
  }

  const unavailable = error?.code === "ASSISTANT_UNAVAILABLE" || error?.code === "QUOTA_EXCEEDED";
  return (
    <KeyboardAvoidingView style={styles.screen} behavior={Platform.OS === "ios" ? "padding" : undefined} keyboardVerticalOffset={90}>
      <ScrollView ref={scroll} style={styles.grow} contentContainerStyle={styles.screenContent} keyboardShouldPersistTaps="handled" onContentSizeChange={() => scroll.current?.scrollToEnd({ animated: true })}>
        <Notice kind="info">{t.assistant.aiNotice(name)}</Notice>
        {turns.length === 0 ? <Muted>{t.assistant.empty}</Muted> : null}
        {turns.map((turn) =>
          turn.who === "user" ? (
            <View key={turn.key} style={{ alignSelf: "flex-end", maxWidth: "88%", backgroundColor: color.accentBg, borderRadius: 10, padding: space.m }}>
              <Muted style={styles.small}>{t.assistant.you}</Muted>
              <T>{turn.text}</T>
            </View>
          ) : (
            <ReplyCard
              key={turn.key}
              reply={turn.reply}
              zone={me.timezone}
              onDecide={(decision) => void decide(turn.key, turn.reply, decision)}
              onModify={() => setHint(t.assistant.modifyHint)}
            />
          ),
        )}
        {busy ? <Muted accessibilityLiveRegion="polite">{t.assistant.thinking}</Muted> : null}
        {unavailable ? (
          <Card>
            <Notice>{error?.code === "QUOTA_EXCEEDED" ? t.errors.QUOTA_EXCEEDED : `${t.assistant.unavailableTitle}. ${t.assistant.unavailableText}`}</Notice>
            <Link href="/event-new" style={styles.link} accessibilityRole="link">
              {t.assistant.formEvent}
            </Link>
            <Link href="/missions/new" style={styles.link} accessibilityRole="link">
              {t.assistant.formMission}
            </Link>
          </Card>
        ) : (
          <Notice>{error ? errorText(error) : ""}</Notice>
        )}
        {turns.length ? (
          <Button
            kind="secondary"
            label={t.assistant.newConversation}
            onPress={() => {
              setTurns([]);
              setConversationId(undefined);
              setError(undefined);
            }}
          />
        ) : null}
      </ScrollView>
      <View style={{ padding: space.m, gap: space.s, backgroundColor: color.surface, borderTopWidth: 1, borderTopColor: color.line }}>
        <Field label={t.assistant.inputLabel} help={hint || undefined} value={text} onChangeText={setText} multiline maxLength={2000} placeholder={t.assistant.placeholder} />
        <Row>
          <Button label={t.assistant.send} disabled={busy || !text.trim()} onPress={() => void send()} />
          <Dictation organizationId={organizationId} disabled={busy} onText={(dictated) => setText((previous) => (previous.trim() ? `${previous.trim()} ${dictated}` : dictated).slice(0, 2000))} />
        </Row>
      </View>
    </KeyboardAvoidingView>
  );
}

function ReplyCard({ reply, zone, onDecide, onModify }: { reply: Reply; zone: string; onDecide: (decision: "approve" | "reject") => void; onModify: () => void }) {
  const awaiting = reply.status === "awaiting_approval";
  return (
    <Card label={reply.assistant.name}>
      <Row>
        <T style={styles.label}>{reply.assistant.name}</T>
        <Badge value="ia" labels={{ ia: t.assistant.aiBadge }} tone="info" />
        {reply.actions.length ? <Badge value={reply.status} labels={t.assistant.status} tone={STATUS_TONE[reply.status]} /> : null}
      </Row>
      {reply.text ? <T>{reply.text}</T> : null}
      {reply.actions.length ? (
        <>
          <Muted style={styles.label}>{t.assistant.proposal}</Muted>
          {reply.actions.map((action, index) => {
            const result = action.result as { type?: string; id?: string } | null;
            const href = action.state === "succeeded" && result?.type === "mission" && result.id ? `/missions/${result.id}` : action.state === "succeeded" && result?.type ? "/agenda" : undefined;
            return (
              <View key={action.id} style={styles.item}>
                <T>{`${index + 1}. ${action.summary}`}</T>
                {reply.status === "executing" ? null : <Badge value={action.state} labels={t.assistant.actionState} />}
                {href && result?.type ? (
                  <Link href={href} style={styles.link} accessibilityRole="link">
                    {t.assistant.openResult[result.type] ?? t.today.open}
                  </Link>
                ) : null}
              </View>
            );
          })}
          {reply.conflicts.length ? <Notice kind="warning">{t.agenda.conflict(reply.conflicts.length)}</Notice> : null}
          {reply.warnings.length ? <Notice kind="warning">{`${t.assistant.warnings} : ${reply.warnings.join(" ")}`}</Notice> : null}
          {awaiting ? (
            <>
              <Row>
                <Button label={t.assistant.confirm} onPress={() => onDecide("approve")} />
                <Button kind="secondary" label={t.assistant.modify} onPress={onModify} />
                <Button kind="danger" label={t.assistant.cancel} onPress={() => onDecide("reject")} />
              </Row>
              {reply.group ? <Muted style={styles.small}>{t.assistant.expires(time(reply.group.expires_at, zone))}</Muted> : null}
            </>
          ) : null}
        </>
      ) : null}
    </Card>
  );
}
