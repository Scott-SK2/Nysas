"use client";

import { MfaSetup } from "@/components/MfaSetup";
import { Shell } from "@/components/Shell";
import { Failure, Loading } from "@/components/states";
import { t } from "@/i18n";
import { SessionProvider, useSession } from "@/lib/session";

function Gate({ children }: { children: React.ReactNode }) {
  const { me, reload } = useSession();
  // Dirigeants et administrateurs : rien n'est accessible avant l'enrôlement MFA (cahier 11.1).
  if (me.mfa_required && !me.mfa_enabled) {
    return (
      <main className="auth">
        <div className="card stack">
          <p className="brand">{t.app.name}</p>
          <h1>{t.mfa.title}</h1>
          <p>{t.mfa.intro}</p>
          <MfaSetup onDone={() => void reload()} />
        </div>
      </main>
    );
  }
  return <Shell>{children}</Shell>;
}

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <SessionProvider
      fallback={(error) => <main className="auth">{error ? <Failure error={error} onRetry={() => window.location.reload()} /> : <Loading />}</main>}
    >
      <Gate>{children}</Gate>
    </SessionProvider>
  );
}
