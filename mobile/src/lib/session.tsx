import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { api, ApiError, API_URL, closeSession, currentRefreshToken, openSession, type Schemas, setSessionLostHandler, toApiError, unwrap } from "@/api/client";

import { registerPush, unregisterPush } from "./push";

type Me = Schemas["Me"];
export type Membership = Schemas["MembershipBrief"];

type Session = {
  /** undefined : démarrage en cours ; null : non connecté. */
  me: Me | null | undefined;
  membership: Membership | undefined;
  bootError: ApiError | undefined;
  signIn: (email: string, password: string, otp?: string) => Promise<void>;
  signOut: () => Promise<void>;
  reload: () => Promise<void>;
  setOrganization: (id: string) => void;
};

const SessionContext = createContext<Session | null>(null);

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession hors de SessionProvider");
  return session;
}

/** Session d'un écran protégé : l'utilisateur y est forcément connecté. */
export function useUser() {
  const session = useSession();
  if (!session.me) throw new Error("écran protégé ouvert sans session");
  return { ...session, me: session.me };
}

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<Me | null>();
  const [bootError, setBootError] = useState<ApiError>();
  const [organizationId, setOrganizationId] = useState<string>();

  const reload = useCallback(async () => {
    try {
      if (!(await currentRefreshToken())) {
        setMe(null);
        return;
      }
      setMe(await unwrap(api.GET("/api/v1/me")));
      setBootError(undefined);
    } catch (cause) {
      const failure = cause instanceof ApiError ? cause : new ApiError(0, "ERROR", "");
      if (failure.status === 401) setMe(null);
      else setBootError(failure); // hors ligne ou panne : la session est gardée, on pourra réessayer
    }
  }, []);

  useEffect(() => {
    setSessionLostHandler(() => setMe(null));
    void reload();
  }, [reload]);

  useEffect(() => {
    // Appareil déjà autorisé : son jeton est (ré)enregistré à chaque ouverture de session, sans rien demander.
    if (me && (!me.mfa_required || me.mfa_enabled)) void registerPush(false);
  }, [me]);

  const session = useMemo<Session>(
    () => ({
      me,
      bootError,
      membership: me?.memberships.find((m) => m.organization_id === organizationId) ?? me?.memberships[0],
      reload,
      setOrganization: setOrganizationId,
      async signIn(email, password, otp) {
        let response: Response;
        try {
          response = await fetch(`${API_URL}/api/v1/auth/token`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ email, password, otp: otp || undefined, use_cookies: false }),
          });
        } catch {
          throw new ApiError(0, "OFFLINE", "");
        }
        const body: unknown = await response.json().catch(() => ({}));
        if (!response.ok) throw toApiError(response.status, body);
        await openSession(body as Schemas["TokenPair"]);
        setMe(await unwrap(api.GET("/api/v1/me")));
      },
      async signOut() {
        await unregisterPush();
        const refresh = await currentRefreshToken();
        if (refresh) await api.POST("/api/v1/auth/logout", { body: { refresh } }).catch(() => undefined);
        await closeSession();
        setMe(null);
      },
    }),
    [me, bootError, organizationId, reload],
  );

  return <SessionContext.Provider value={session}>{children}</SessionContext.Provider>;
}

export const isAdmin = (membership: Membership | undefined) => membership?.role === "owner" || membership?.role === "org_admin";
