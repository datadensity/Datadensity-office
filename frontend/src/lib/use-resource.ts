"use client";

import { useCallback, useEffect, useState } from "react";

export interface Resource<T> {
  data: T | null;
  error: unknown;
  loading: boolean;
  reload: () => Promise<void>;
  /** Replace the data locally, e.g. with the record a successful write returned. */
  set: (data: T) => void;
}

/**
 * Loads data on mount and whenever `key` changes. `key` should capture every
 * input of `fetcher` (e.g. a JSON of the filters), so results never mix.
 */
export function useResource<T>(fetcher: () => Promise<T>, key: string): Resource<T> {
  const [state, setState] = useState<{ key: string; data: T | null; error: unknown }>({
    key: "",
    data: null,
    error: null,
  });
  const [loading, setLoading] = useState(true);

  // `fetcher` is a new function each render; `key` decides when to refetch.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const load = useCallback(fetcher, [key]);

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const data = await load();
      setState({ key, data, error: null });
    } catch (error) {
      setState((s) => ({ ...s, key, error }));
    } finally {
      setLoading(false);
    }
  }, [load, key]);

  useEffect(() => {
    let cancelled = false;
    load()
      .then((data) => !cancelled && setState({ key, data, error: null }))
      .catch((error) => !cancelled && setState((s) => ({ ...s, key, error })))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [load, key]);

  const set = useCallback((data: T) => setState({ key, data, error: null }), [key]);

  return {
    // Never show data that belongs to a previous key.
    data: state.key === key ? state.data : null,
    error: state.key === key ? state.error : null,
    loading: loading || state.key !== key,
    reload,
    set,
  };
}
