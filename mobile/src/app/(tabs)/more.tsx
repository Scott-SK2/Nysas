import { useRouter } from "expo-router";

import { t } from "@/i18n";
import { useUser } from "@/lib/session";
import { Button, Card, Choice, confirm, Muted, Screen, T } from "@/ui/components";

export default function More() {
  const { me, membership, setOrganization, signOut } = useUser();
  const router = useRouter();
  return (
    <Screen>
      <Card>
        <T style={{ fontWeight: "700" }}>{me.full_name}</T>
        <Muted>{`${me.email} · ${t.role[membership?.role ?? ""] ?? ""}`}</Muted>
        {me.memberships.length > 1 ? (
          <Choice
            label={t.mobile.organization}
            value={membership?.organization_id ?? ""}
            onChange={setOrganization}
            options={me.memberships.map((item) => ({ value: item.organization_id, label: item.organization_name }))}
          />
        ) : (
          <Muted>{membership?.organization_name ?? ""}</Muted>
        )}
      </Card>
      {membership?.can_use_assistant ? <Button kind="secondary" label={t.nav.requests} onPress={() => router.push("/requests")} /> : null}
      <Button kind="secondary" label={t.nav.notifications} onPress={() => router.push("/notifications")} />
      <Button kind="secondary" label={t.nav.settings} onPress={() => router.push("/settings")} />
      <Muted>{t.mobile.webOnly}</Muted>
      <Button kind="danger" label={t.mobile.logout} onPress={() => confirm(`${t.mobile.logout} ?`, () => void signOut())} />
    </Screen>
  );
}
