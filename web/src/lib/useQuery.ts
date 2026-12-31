"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError } from "@/api/client";

export type Query<T> = {
  data: T | undefined;
  error: ApiError | undefined;
  loading: boolean;
  reload: () => Promise<void>;
};

/** Charge une donnée et expose les états chargement, erreur (dont hors ligne et accès refusé) et succès. */
export function useQuery<T>(load: () => Promise<T>, deps: unknown[]): Query<T> {
  const [state, setState] = useState<{ data?: T; error?: ApiError; loading: boolean }>({ loading: true });
  const latest = useRef(0);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const stable = useCallback(load, deps);

  const reload = useCallback(async () => {
    const ticket = ++latest.current;
    setState((previous) => ({ ...previous, loading: true }));
    try {
      const data = await stable();
      if (ticket === latest.current) setState({ data, loading: false });
    } catch (cause) {
      const error = cause instanceof ApiError ? cause : new ApiError(0, "ERROR", "");
      if (ticket === latest.current) setState({ error, loading: false });
    }
  }, [stable]);

  useEffect(() => {
    void reload();
  }, [reload]);

  return { data: state.data, error: state.error, loading: state.loading, reload };
}
