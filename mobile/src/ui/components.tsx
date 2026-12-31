import { useState } from "react";
import {
  ActivityIndicator,
  Alert as NativeAlert,
  Platform,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  type TextInputProps,
  type TextProps,
  View,
} from "react-native";

import { ApiError } from "@/api/client";
import { t } from "@/i18n";
import type { Query } from "@/lib/useQuery";

import { color, space, tones } from "./theme";

export function T({ style, ...props }: TextProps) {
  return <Text {...props} style={[styles.text, style]} />;
}
export const Muted = ({ style, ...props }: TextProps) => <T {...props} style={[styles.muted, style]} />;
export const Title = ({ style, ...props }: TextProps) => <T accessibilityRole="header" {...props} style={[styles.title, style]} />;
export const Heading = ({ style, ...props }: TextProps) => <T accessibilityRole="header" {...props} style={[styles.heading, style]} />;

/** Page défilante ; tirer vers le bas recharge les données. */
export function Screen({ children, onRefresh }: { children: React.ReactNode; onRefresh?: () => Promise<unknown> }) {
  const [refreshing, setRefreshing] = useState(false);
  return (
    <ScrollView
      style={styles.screen}
      contentContainerStyle={styles.screenContent}
      keyboardShouldPersistTaps="handled"
      refreshControl={
        onRefresh ? (
          <RefreshControl
            refreshing={refreshing}
            onRefresh={() => {
              setRefreshing(true);
              void onRefresh().finally(() => setRefreshing(false));
            }}
          />
        ) : undefined
      }
    >
      {children}
    </ScrollView>
  );
}

export function Card({ children, label }: { children: React.ReactNode; label?: string }) {
  return (
    <View style={styles.card} accessibilityLabel={label}>
      {children}
    </View>
  );
}

export function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <View style={styles.card}>
      <Heading>{title}</Heading>
      {children}
    </View>
  );
}

type ButtonProps = { label: string; onPress: () => void; kind?: "primary" | "secondary" | "danger"; disabled?: boolean; accessibilityLabel?: string };

export function Button({ label, onPress, kind = "primary", disabled, accessibilityLabel }: ButtonProps) {
  const palette = kind === "primary" ? { bg: color.accent, fg: "#ffffff", border: color.accent } : kind === "danger" ? { bg: color.surface, fg: color.danger, border: color.danger } : { bg: color.surface, fg: color.accent, border: color.accent };
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ disabled: Boolean(disabled) }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [styles.button, { backgroundColor: palette.bg, borderColor: palette.border, opacity: disabled ? 0.5 : pressed ? 0.8 : 1 }]}
    >
      <Text style={[styles.buttonText, { color: palette.fg }]}>{label}</Text>
    </Pressable>
  );
}

export function Row({ children }: { children: React.ReactNode }) {
  return <View style={styles.row}>{children}</View>;
}

export function Field({ label, help, ...input }: { label: string; help?: string } & TextInputProps) {
  return (
    <View style={styles.field}>
      <T style={styles.label}>{label}</T>
      <TextInput accessibilityLabel={label} accessibilityHint={help} placeholderTextColor={color.muted} {...input} style={[styles.input, input.multiline ? styles.multiline : null]} />
      {help ? <Muted style={styles.small}>{help}</Muted> : null}
    </View>
  );
}

export function Toggle({ label, value, onChange }: { label: string; value: boolean; onChange: (value: boolean) => void }) {
  return (
    <View style={styles.toggle}>
      <T style={styles.grow}>{label}</T>
      <Switch accessibilityLabel={label} value={value} onValueChange={onChange} />
    </View>
  );
}

/** Choix unique parmi quelques options, en pastilles. */
export function Choice<V extends string>({ label, value, options, onChange }: { label: string; value: V; options: { value: V; label: string }[]; onChange: (value: V) => void }) {
  return (
    <View style={styles.field} accessibilityRole="radiogroup" accessibilityLabel={label}>
      <T style={styles.label}>{label}</T>
      <View style={styles.row}>
        {options.map((option) => {
          const selected = option.value === value;
          return (
            <Pressable
              key={option.value}
              accessibilityRole="radio"
              accessibilityLabel={option.label}
              accessibilityState={{ selected, checked: selected }}
              onPress={() => onChange(option.value)}
              style={[styles.chip, selected ? styles.chipOn : null]}
            >
              <Text style={[styles.chipText, selected ? styles.chipTextOn : null]}>{option.label}</Text>
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

const TONE: Record<string, string> = {
  draft: "neutral", awaiting_response: "waiting", confirmed: "info", in_progress: "info", blocked: "danger",
  in_review: "waiting", done: "success", cancelled: "neutral",
  pending: "waiting", accepted: "success", declined: "danger", clarification: "waiting", expired: "danger", reconfirm: "waiting",
  proposed: "waiting", approved: "info", executing: "info", succeeded: "success", failed: "danger", rejected: "neutral",
  clean: "success", overdue: "danger",
};

export function Badge({ value, labels, tone }: { value: string; labels: Record<string, string>; tone?: string }) {
  const palette = tones[tone ?? TONE[value] ?? "neutral"] ?? tones.neutral!;
  return (
    <View style={[styles.badge, { backgroundColor: palette.bg }]}>
      <Text style={[styles.badgeText, { color: palette.fg }]}>{labels[value] ?? value}</Text>
    </View>
  );
}

export function Notice({ kind = "error", children }: { kind?: "error" | "success" | "info" | "warning"; children?: string }) {
  if (!children) return null;
  const palette = tones[{ error: "danger", success: "success", info: "info", warning: "waiting" }[kind]]!;
  return (
    <View accessibilityRole={kind === "error" || kind === "warning" ? "alert" : undefined} accessibilityLiveRegion="polite" style={[styles.notice, { backgroundColor: palette.bg, borderColor: palette.fg }]}>
      <Text style={[styles.text, { color: palette.fg }]}>{children}</Text>
    </View>
  );
}

/** Message d'une action qui a échoué. */
export function errorText(error: unknown): string {
  const failure = error as ApiError;
  if (failure?.code === "VALIDATION_ERROR") {
    const details = Object.values(failure.fields ?? {}).flat().filter((x) => typeof x === "string");
    if (details.length === 0) return failure.message || t.errors.VALIDATION_ERROR!;
    return [t.errors.VALIDATION_ERROR, ...details].join(" ");
  }
  if (failure?.code === "OFFLINE") return t.mobile.apiHelp;
  if (failure?.status === 403 || failure?.code === "INVALID_TRANSITION") return failure.message || t.errors[failure.code] || t.errors.ERROR!;
  return t.errors[failure?.code ?? "ERROR"] ?? failure?.message ?? t.errors.ERROR!;
}

export function Empty({ children }: { children: string }) {
  return <Muted>{children}</Muted>;
}

/** États d'un chargement : en cours, hors ligne, accès refusé, introuvable, erreur — puis le contenu. */
export function Resource<D>({ query, children }: { query: Query<D>; children: (data: D) => React.ReactNode }) {
  if (query.data !== undefined) return <>{children(query.data)}</>;
  if (query.error) {
    const error = query.error;
    const s = t.states;
    const text =
      error.code === "OFFLINE"
        ? `${s.offlineTitle}. ${s.offlineText}`
        : error.status === 403
          ? `${s.forbiddenTitle}. ${s.forbiddenText}`
          : error.status === 404
            ? `${s.notFoundTitle}. ${s.notFoundText}`
            : `${s.errorTitle}. ${s.errorText}`;
    return (
      <View style={styles.stack}>
        <Notice kind={error.code === "OFFLINE" ? "warning" : "error"}>{text}</Notice>
        <Button kind="secondary" label={t.common.retry} onPress={() => void query.reload()} />
      </View>
    );
  }
  return <ActivityIndicator accessibilityLabel={t.common.loading} color={color.accent} style={styles.loading} />;
}

/** Confirmation avant une action sans retour. */
export function confirm(message: string, onYes: () => void) {
  if (Platform.OS === "web") {
    if (window.confirm(message)) onYes();
    return;
  }
  NativeAlert.alert("", message, [
    { text: t.common.cancel, style: "cancel" },
    { text: t.common.confirm, style: "destructive", onPress: onYes },
  ]);
}

export const styles = StyleSheet.create({
  text: { color: color.text, fontSize: 16, lineHeight: 22 },
  muted: { color: color.muted },
  small: { fontSize: 14, lineHeight: 19 },
  title: { fontSize: 24, lineHeight: 30, fontWeight: "700", color: color.night },
  heading: { fontSize: 18, lineHeight: 24, fontWeight: "700", color: color.night },
  screen: { flex: 1, backgroundColor: color.background },
  screenContent: { padding: space.l, gap: space.l, paddingBottom: space.xl * 2 },
  card: { backgroundColor: color.surface, borderRadius: 10, borderWidth: 1, borderColor: color.line, padding: space.l, gap: space.m },
  stack: { gap: space.m },
  row: { flexDirection: "row", flexWrap: "wrap", gap: space.s, alignItems: "center" },
  between: { flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start", gap: space.s },
  grow: { flex: 1 },
  item: { borderTopWidth: 1, borderTopColor: color.line, paddingTop: space.m, gap: space.xs },
  button: { minHeight: 44, paddingHorizontal: space.l, paddingVertical: space.s, borderRadius: 8, borderWidth: 1, alignItems: "center", justifyContent: "center" },
  buttonText: { fontSize: 16, fontWeight: "600" },
  field: { gap: space.xs },
  label: { fontWeight: "600" },
  input: { minHeight: 44, borderWidth: 1, borderColor: color.muted, borderRadius: 8, paddingHorizontal: space.m, paddingVertical: space.s, fontSize: 16, color: color.text, backgroundColor: color.surface },
  multiline: { minHeight: 96, textAlignVertical: "top" },
  toggle: { flexDirection: "row", alignItems: "center", gap: space.m, minHeight: 44 },
  chip: { minHeight: 44, paddingHorizontal: space.m, justifyContent: "center", borderRadius: 22, borderWidth: 1, borderColor: color.muted, backgroundColor: color.surface },
  chipOn: { backgroundColor: color.accent, borderColor: color.accent },
  chipText: { color: color.text, fontSize: 15 },
  chipTextOn: { color: "#ffffff", fontWeight: "600" },
  badge: { borderRadius: 12, paddingHorizontal: space.s, paddingVertical: 2, alignSelf: "flex-start" },
  badgeText: { fontSize: 13, fontWeight: "600" },
  notice: { borderLeftWidth: 4, borderRadius: 6, padding: space.m },
  loading: { padding: space.xl },
  link: { color: color.accent, fontWeight: "600", textDecorationLine: "underline" },
});
