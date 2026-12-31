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
  // La fonction de chargement la plus récente est gardée à part : `reload` reste stable d'un rendu à l'autre.
  const current = useRef(load);
  useEffect(() => {
    current.current = load;
  });
  const key = JSON.stringify(deps);

  const reload = useCallback(async () => {
    const ticket = ++latest.current;
    setState((previous) => ({ ...previous, loading: true }));
    try {
      const data = await current.current();
      if (ticket === latest.current) setState({ data, loading: false });
    } catch (cause) {
      const error = cause instanceof ApiError ? cause : new ApiError(0, "ERROR", "");
      if (ticket === latest.current) setState({ error, loading: false });
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [key, reload]);

  return { data: state.data, error: state.error, loading: state.loading, reload };
}
