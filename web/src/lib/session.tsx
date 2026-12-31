"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { api, ApiError, type Schemas, unwrap } from "@/api/client";

type Me = Schemas["Me"];
type Membership = Schemas["MembershipBrief"];

type Session = {
  me: Me;
  membership: Membership | undefined;
  setOrganization: (id: string) => void;
  reload: () => Promise<void>;
  logout: () => Promise<void>;
};

const SessionContext = createContext<Session | null>(null);
const STORAGE_KEY = "nysas.organization";

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession hors de SessionProvider");
  return session;
}

/** Organisation active, fuseau et droits de l'utilisateur connecté. Redirige vers la connexion sinon. */
export function SessionProvider({ children, fallback }: { children: React.ReactNode; fallback: (error?: ApiError) => React.ReactNode }) {
  const [me, setMe] = useState<Me>();
  const [error, setError] = useState<ApiError>();
  const [organizationId, setOrganizationId] = useState<string>();

  const reload = useCallback(async () => {
    try {
      setMe(await unwrap(api.GET("/api/v1/me")));
      setError(undefined);
    } catch (cause) {
      const failure = cause instanceof ApiError ? cause : new ApiError(0, "ERROR", "");
      if (failure.status === 401) {
        window.location.assign(`/auth?next=${encodeURIComponent(window.location.pathname)}`);
        return;
      }
      setError(failure);
    }
  }, []);

  useEffect(() => {
    setOrganizationId(window.localStorage.getItem(STORAGE_KEY) ?? undefined);
    void reload();
  }, [reload]);

  const session = useMemo<Session | null>(() => {
    if (!me) return null;
    const membership = me.memberships.find((m) => m.organization_id === organizationId) ?? me.memberships[0];
    return {
      me,
      membership,
      reload,
      setOrganization(id) {
        window.localStorage.setItem(STORAGE_KEY, id);
        setOrganizationId(id);
      },
      async logout() {
        await api.POST("/api/v1/auth/logout", { body: {} }).catch(() => undefined);
        window.location.assign("/auth");
      },
    };
  }, [me, organizationId, reload]);

  if (!session) return <>{fallback(error)}</>;
  return <SessionContext.Provider value={session}>{children}</SessionContext.Provider>;
}

export const isAdmin = (membership: Membership | undefined) => membership?.role === "owner" || membership?.role === "org_admin";
